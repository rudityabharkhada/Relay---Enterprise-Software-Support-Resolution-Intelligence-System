import unittest

from compatibility import PAGE, matrix_lookup
from rag import extract_answer
from vector_store import search


class CompatibilityTests(unittest.TestCase):
    def test_question_selects_the_requested_row_and_column(self):
        for version, component, expected in [
            ("3.3.x", "Python", "3.8 or 3.9"),
            ("3.5.x", "Python", "3.10 or 3.11"),
            ("3.4.x", "Node.js", "16.x or 18.x"),
            ("3.2.x", "Redis", "5.0+"),
        ]:
            with self.subTest(version=version, component=component):
                question = f"What should be the {component} version for ERIS version {version} in Version Compatibility Matrix?"
                sources = search(None, question)
                answer = extract_answer(question, sources)
                self.assertEqual(answer, [{"text": f"ERIS {version} supports {component} {expected}.",
                                           "url": "/manuals/Product_Installation_Setup_Guide.pdf#page=5"}])
                self.assertIn(sources[0]["excerpt"], " ".join(PAGE["text"].split()))

    def test_ambiguous_or_unlisted_versions_are_not_guessed(self):
        for query in ("ERIS 9.9.x Python", "Compare Python for ERIS 3.3.x and 3.4.x"):
            self.assertIsNone(matrix_lookup(query))

    def test_table_fields_do_not_include_other_rows_or_columns(self):
        for question, value in [
            ("What is the version of docker software in software dependencies table ?", "20.10+"),
            ("Which Docker Compose version is required?", "2.0+"),
            ("What is the purpose of Docker?", "Container runtime"),
            ("What is the recommended RAM?", "16 GB"),
            ("What is the default DB_PORT?", "5432"),
        ]:
            with self.subTest(question=question):
                sources = search(None, question)
                self.assertEqual([c["text"] for c in extract_answer(question, sources)], [value])

    def test_missing_dependency_does_not_return_a_neighbor(self):
        sources = search(None, "What is the Docker version?")
        self.assertEqual(extract_answer("What is the Podman version in the software dependencies table?", sources), [])
