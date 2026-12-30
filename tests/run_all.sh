#!/bin/sh
# offline tests (no internet needed)
cd "$(dirname "$0")/.." || exit 1
python3 tests/test_speech.py && python3 tests/test_captions.py && python3 tests/test_gemini.py && python3 tests/test_llm.py && python3 tests/test_mail.py && python3 tests/test_parse.py && python3 tests/test_director.py && python3 tests/test_motion.py && python3 tests/test_blocked.py && python3 tests/test_research.py && python3 tests/test_music.py && (cd worker && node --test worker.test.mjs 2>&1 | grep -E "^# (pass|fail)")
