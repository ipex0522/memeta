"""Power requests are mocked; these tests never alter PC power settings."""
import threading
import unittest
from unittest.mock import Mock, call, patch

import main
import power_management as power


class PowerManagementTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock(return_value=power.ES_CONTINUOUS)
        library = Mock(SetThreadExecutionState=self.api)
        self.loader = patch.object(power.ctypes, "WinDLL", return_value=library, create=True)
        self.loader.start()
        self.addCleanup(self.loader.stop)
        platform = patch.object(power.sys, "platform", "win32")
        platform.start()
        self.addCleanup(platform.stop)
        self.log = Mock()

    def test_acquire_and_restore_on_same_thread_without_display_flag(self):
        threads = []
        self.api.side_effect = lambda flags: threads.append(threading.get_ident()) or power.ES_CONTINUOUS
        with power.prevent_idle_sleep(self.log):
            self.api.assert_called_once_with(0x80000001)
        self.assertEqual(self.api.call_args_list, [call(0x80000001), call(0x80000000)])
        self.assertEqual(threads, [threading.get_ident()] * 2)
        self.assertEqual(self.api.argtypes, [power.ctypes.c_uint32])
        self.assertIs(self.api.restype, power.ctypes.c_uint32)

    def test_restores_existing_thread_requirements(self):
        self.api.return_value = 0x80000002
        with power.prevent_idle_sleep(self.log):
            pass
        self.api.assert_called_with(0x80000002)

    def test_exception_still_restores_and_propagates(self):
        with self.assertRaisesRegex(RuntimeError, "retrieve failed"):
            with power.prevent_idle_sleep(self.log):
                raise RuntimeError("retrieve failed")
        self.api.assert_called_with(power.ES_CONTINUOUS)
        self.assertEqual(self.api.call_count, 2)

    def test_acquire_failure_warns_and_allows_work_without_release(self):
        for failure in (0, OSError("unavailable")):
            with self.subTest(failure=failure):
                self.api.reset_mock(side_effect=True)
                self.api.side_effect = [failure]
                self.log.reset_mock()
                work = Mock()
                with power.prevent_idle_sleep(self.log):
                    work()
                work.assert_called_once()
                self.api.assert_called_once()
                self.assertEqual(self.log.call_args.kwargs["level"], "warning")

    def test_release_failure_warns_without_masking_original_exception(self):
        for failure in (0, OSError("release unavailable")):
            with self.subTest(failure=failure):
                self.api.side_effect = [power.ES_CONTINUOUS, failure]
                with self.assertRaisesRegex(ValueError, "original error"):
                    with power.prevent_idle_sleep(self.log):
                        raise ValueError("original error")
                self.assertEqual(self.log.call_args.kwargs["level"], "warning")

    def test_non_windows_no_api_call(self):
        with patch.object(power.sys, "platform", "linux"):
            with power.prevent_idle_sleep(self.log):
                pass
        self.api.assert_not_called()
        self.log.assert_not_called()

    def test_batch_holds_request_across_orgs_backup_diff_and_cancellation(self):
        for mode in ("success", "cancel", "error", "empty"):
            with self.subTest(mode=mode):
                self.api.reset_mock()
                app = Mock()
                app.app_config = {"orgs": {}}
                app.cancel_event = threading.Event()
                app.after.side_effect = lambda delay, callback, *args: callback(*args)
                app.run_retrieve_batch.side_effect = lambda orgs: main.MemetaApp.run_retrieve_batch(app, orgs)
                visited = []

                def stream(alias, **kwargs):
                    visited.append(alias)
                    self.api.assert_called_once_with(0x80000001)
                    if mode == "error":
                        yield "error", "CLI error"
                        return
                    if mode == "cancel":
                        app.cancel_event.set()
                        yield "error", "cancelled"
                        return
                    if mode == "empty":
                        yield "empty", "no files"
                    yield "diff", "backup and diff completed"
                    self.api.assert_called_once_with(0x80000001)
                    yield "success", ("backup", "{}")

                with patch.object(main.Path, "exists", return_value=True), patch.object(
                    main.metadata_fetcher, "retrieve_metadata_stream", side_effect=stream
                ):
                    main.MemetaApp.retrieve_worker_wrapper(app, ["org1", "org2"])
                self.assertEqual(visited, ["org1"] if mode == "cancel" else ["org1", "org2"])
                self.assertEqual(self.api.call_args_list, [call(0x80000001), call(0x80000000)])
                app.finish_retrieve_batch.assert_called_once()

    def test_worker_unexpected_exception_releases_before_error_completion(self):
        app = Mock()
        app.cancel_event = threading.Event()
        app.run_retrieve_batch.side_effect = RuntimeError("unexpected")
        app.after.side_effect = lambda *args: self.api.assert_called_with(power.ES_CONTINUOUS)
        main.MemetaApp.retrieve_worker_wrapper(app, ["org1"])
        self.assertEqual(self.api.call_count, 2)
        app.after.assert_called_once()


if __name__ == "__main__":
    unittest.main()
