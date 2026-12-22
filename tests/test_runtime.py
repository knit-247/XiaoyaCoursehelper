from pathlib import Path
import tempfile
import unittest

from runtime import InstanceLock, instance_dir


class InstanceTests(unittest.TestCase):
    def test_same_instance_lock_is_exclusive_and_released(self):
        with tempfile.TemporaryDirectory() as d:
            first, second = InstanceLock(Path(d)), InstanceLock(Path(d))
            first.acquire()
            try:
                with self.assertRaises(RuntimeError):
                    second.acquire()
            finally:
                first.release()
            second.acquire()
            second.release()

    def test_distinct_instances_have_distinct_data_and_locks(self):
        self.assertEqual(len({instance_dir(i) for i in range(1, 5)}), 4)
        with tempfile.TemporaryDirectory() as d:
            one, two = InstanceLock(Path(d) / 'one'), InstanceLock(Path(d) / 'two')
            one.acquire()
            two.acquire()
            two.release()
            one.release()
        for invalid in (0, 5):
            with self.assertRaises(ValueError):
                instance_dir(invalid)


if __name__ == '__main__':
    unittest.main()
