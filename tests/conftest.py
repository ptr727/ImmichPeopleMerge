import pytest
import synthetic


@pytest.fixture(scope="session")
def corpus() -> synthetic.Corpus:
    """The small synthetic corpus, shared read-only; a test that mutates builds its own Library from it."""
    return synthetic.small()
