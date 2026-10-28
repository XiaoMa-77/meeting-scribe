"""Sentence boundaries must survive transport chunks and short pauses."""

import numpy as np

from meeting_scribe.streaming import Segmenter
from meeting_scribe.sentences import SentenceBuffer


def test_preview_keeps_audio_until_a_real_pause():
    segmenter = Segmenter()
    voice = np.full(1600, 6000, dtype="<i2").tobytes()
    silence = bytes(3200)
    chunks = []
    for _ in range(70):
        chunks.extend(segmenter.push(voice))
    assert chunks and all(not chunk.final for chunk in chunks)
    assert segmenter.length == 112000
    # A 0.7 second hesitation is not a sentence boundary.
    for _ in range(7):
        chunks.extend(segmenter.push(silence))
    assert all(not chunk.final for chunk in chunks)
    for _ in range(5):
        chunks.extend(segmenter.push(silence))
    assert chunks[-1].final and chunks[-1].reason == "silence"
    assert chunks[-1].start == chunks[0].start
    assert len(chunks[-1].samples) > len(chunks[0].samples)


def test_snapshot_replaces_unstable_words_instead_of_appending_them():
    buffer = SentenceBuffer()
    assert buffer.update("We will discuss the neural net", 0) == []
    assert buffer.update("We will discuss the neural networks today.", 0) == []
    assert buffer.preview == "We will discuss the neural networks today."
    result = buffer.update("We will discuss the neural networks today.", 0,
                           final=True, reason="silence")
    assert [item.text for item in result] == ["We will discuss the neural networks today."]
    assert buffer.preview == ""


def test_stable_sentences_translate_while_the_next_sentence_is_still_spoken():
    buffer = SentenceBuffer()
    result = buffer.update("Welcome everyone. Today we will discuss", 0)
    assert [item.text for item in result] == ["Welcome everyone."]
    assert buffer.preview == "Today we will discuss"
    result = buffer.update("Welcome everyone. Today we will discuss attention.", 0,
                           final=True, reason="silence")
    assert [item.text for item in result] == ["Today we will discuss attention."]


def test_unfinished_sentence_continues_across_pauses():
    buffer = SentenceBuffer()
    assert buffer.update("The reason we use attention is", 0,
                         final=True, reason="silence") == []
    result = buffer.update("that it helps us understand the context.", 6,
                           final=True, reason="silence")
    assert [item.text for item in result] == [
        "The reason we use attention is that it helps us understand the context."]
    assert result[0].start == 0


def test_forced_window_end_is_not_a_sentence_boundary_even_with_asr_period():
    buffer = SentenceBuffer()
    assert buffer.update("We compare the results.", 0,
                         final=True, reason="limit") == []
    result = buffer.update("with the baseline model.", 24,
                           final=True, reason="silence")
    assert [item.text for item in result] == [
        "We compare the results with the baseline model."]


def test_abbreviations_decimals_and_initials_do_not_end_sentences():
    buffer = SentenceBuffer()
    text = "Dr. Smith measured 3.14 units in the U.S. lab. Next we compare"
    result = buffer.update(text, 0)
    assert [item.text for item in result] == ["Dr. Smith measured 3.14 units in the U.S. lab."]
    assert buffer.preview == "Next we compare"


def test_stop_preserves_an_unfinished_tail_and_marks_it_as_incomplete():
    buffer = SentenceBuffer()
    buffer.update("This sentence was interrupted", 0)
    tail = buffer.flush()
    assert tail.text == "This sentence was interrupted"
    assert tail.complete is False
    assert buffer.flush() is None


def test_no_punctuation_does_not_accumulate_unbounded_text():
    buffer = SentenceBuffer()
    result = buffer.update("word " * 300, 0, final=True, reason="silence")
    assert result and result[0].complete is False
    assert buffer.preview == ""


def test_punctuation_revision_does_not_drop_the_rest_of_a_sentence():
    buffer = SentenceBuffer()
    result = buffer.update("Welcome everyone. We will discuss", 0)
    assert [item.text for item in result] == ["Welcome everyone."]
    result = buffer.update("Welcome everyone, we will discuss attention.", 0,
                           final=True, reason="silence")
    assert [item.text for item in result] == ["we will discuss attention."]


def test_forced_window_preserves_a_period_before_a_new_sentence():
    buffer = SentenceBuffer()
    buffer.update("Today we discuss neural networks.", 0, final=True, reason="limit")
    result = buffer.update("Attention helps us understand context.", 24,
                           final=True, reason="silence")
    assert [item.text for item in result] == [
        "Today we discuss neural networks. Attention helps us understand context."]


def test_empty_final_recognition_does_not_erase_the_last_good_preview():
    buffer = SentenceBuffer()
    buffer.update("An unfinished thought", 0)
    assert buffer.update("", 0, final=True, reason="stop") == []
    assert buffer.flush().text == "An unfinished thought"
