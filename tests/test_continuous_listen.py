#!/usr/bin/env python3
"""
Offline tests for the always-on voice mode (audio_service.ContinuousListener + orchestrator wiring).
A scripted fake STT stands in for the microphone.

Run: friday_env/bin/python3 tests/test_continuous_listen.py
"""

import os
import sys
import threading
import time
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from audio_service import ContinuousListener  # noqa: E402


class FakeSTT:
    """Returns scripted utterances, then silence; records whether recording was gated."""

    def __init__(self, utterances):
        self.utterances = list(utterances)
        self.calls = 0

    def listen_and_transcribe(self, timeout=5, phrase_time_limit=10, should_stop=None):
        self.calls += 1
        time.sleep(0.01)
        if should_stop and should_stop():
            return ""
        return self.utterances.pop(0) if self.utterances else ""


def wait_for(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class ContinuousListenerTests(unittest.TestCase):

    def test_sentences_reach_callback_and_noise_is_dropped(self):
        heard = []
        stt = FakeSTT(["Dziękuję.", "sprawdź stan systemu", "Napisy stworzone przez społeczność Amara.org", "jaka jest pogoda"])
        lst = ContinuousListener(stt, heard.append, can_listen=lambda: True)
        lst.start()
        self.assertTrue(wait_for(lambda: len(heard) == 2))
        lst.stop()
        self.assertEqual(heard, ["sprawdź stan systemu", "jaka jest pogoda"])

    def test_mic_stays_closed_while_assistant_is_busy(self):
        heard = []
        busy = threading.Event()
        busy.set()
        stt = FakeSTT(["polecenie"])
        lst = ContinuousListener(stt, heard.append, can_listen=lambda: not busy.is_set())
        lst.start()
        time.sleep(0.4)
        self.assertEqual(stt.calls, 0)          # never opened the mic while answering / speaking
        busy.clear()
        self.assertTrue(wait_for(lambda: heard == ["polecenie"]))
        lst.stop()

    def test_pause_and_stop(self):
        heard = []
        stt = FakeSTT(["a b c"] * 50)
        lst = ContinuousListener(stt, heard.append, can_listen=lambda: True)
        lst.start()
        self.assertTrue(wait_for(lambda: heard))
        lst.pause()
        n = len(heard)
        time.sleep(0.3)
        self.assertLessEqual(len(heard), n + 1)
        lst.stop()
        self.assertFalse(lst.listening)

    def test_noise_filter(self):
        for t in ("", ".", "Dziękuję.", "dzięki", "Thank you.", "napisy stworzone przez społeczność amara.org", "you"):
            self.assertTrue(ContinuousListener.is_noise(t), t)
        for t in ("dziękuję za pomoc z tym skryptem", "otwórz przeglądarkę", "ok"):
            self.assertFalse(ContinuousListener.is_noise(t), t)


class OrchestratorWiringTests(unittest.TestCase):
    """set_continuous_listening / _on_continuous_utterance without building the heavy orchestrator."""

    def make(self):
        from friday import FridayOrchestrator
        o = FridayOrchestrator.__new__(FridayOrchestrator)
        o.stt = types.SimpleNamespace(available=True, uses_whisper=True,
                                      listen_and_transcribe=lambda **k: (time.sleep(0.02), "")[1])
        o.tts = types.SimpleNamespace(is_speaking=False)
        o.llm = types.SimpleNamespace(clean_transcript=lambda t: t)
        o._query_lock = threading.Lock()
        o.wake_listener = None
        o.continuous_listener = None
        o.gui_window = None
        o._cli_bubble = None
        o.bubbles, o.queries, o.saved = [], [], []
        o._bubble = lambda s, t, h=False: o.bubbles.append((s, t))
        o.process_query = lambda q: o.queries.append(q)
        o.config = types.SimpleNamespace(audio=types.SimpleNamespace(continuous_listening=False),
                                         save=lambda: o.saved.append(True))
        return o

    def test_toggle_persists_and_reports(self):
        o = self.make()
        self.assertTrue(o.set_continuous_listening(True))
        self.assertTrue(o.continuous_listening)
        self.assertTrue(o.config.audio.continuous_listening)
        self.assertIn("lokalnie", o.bubbles[-1][1])
        self.assertFalse(o.set_continuous_listening(False))
        self.assertFalse(o.continuous_listening)
        self.assertFalse(o.config.audio.continuous_listening)
        self.assertEqual(len(o.saved), 2)

    def test_unavailable_stt_refuses(self):
        o = self.make()
        o.stt.available = False
        self.assertFalse(o.set_continuous_listening(True))
        self.assertIsNone(o.continuous_listener)
        self.assertIn("niedostępny", o.bubbles[0][1])

    def test_utterance_becomes_query_and_stop_phrase_disables(self):
        o = self.make()
        o.set_continuous_listening(True)
        o._on_continuous_utterance("sprawdź aktualizacje")
        self.assertEqual(o.queries, ["sprawdź aktualizacje"])
        o._on_continuous_utterance("Friday, przestań słuchać")
        self.assertTrue(wait_for(lambda: not o.continuous_listening))
        self.assertEqual(o.queries, ["sprawdź aktualizacje"])   # the stop phrase is not sent to the model

    def test_gate_closes_while_query_runs_or_tts_speaks(self):
        o = self.make()
        o.set_continuous_listening(True)
        gate = o.continuous_listener.can_listen
        self.assertTrue(gate())
        with o._query_lock:
            self.assertFalse(gate())
        o.tts.is_speaking = True
        self.assertFalse(gate())
        o.set_continuous_listening(False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
