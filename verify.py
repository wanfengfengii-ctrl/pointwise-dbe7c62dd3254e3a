import subprocess
import sys
import unittest


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.discover('tests')
    original_ok = unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()
    results = [int(not original_ok)]
    for script in ('incident.py', 'review_shift.py'):
        result = subprocess.run([sys.executable, '-B', script], check=False)
        results.append(result.returncode if result.returncode >= 0 else 2)
    raise SystemExit(max(results))
