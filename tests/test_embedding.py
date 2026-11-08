import pytest

pytest.importorskip("sentence_transformers")

import numpy as np

from rafeeq.rag.embedding import DIMENSIONS, embed


def test_one_unit_vector_per_text() -> None:
    vectors = embed(["كم مدة الضمان؟", "How long is the warranty?"])
    assert vectors.shape == (2, DIMENSIONS)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-3)


def test_same_meaning_is_closer_than_different_topic() -> None:
    question, same_en, other_topic = embed(
        ["كم مدة الضمان؟", "How long is the warranty?", "كم رسوم الشحن لمصر؟"]
    )
    assert question @ same_en > question @ other_topic
