import os, unittest
from unittest.mock import patch
from ai_processor import _normalize, analyze_with_gemini, AIConfigurationError

class GeminiProcessorTests(unittest.TestCase):
    def test_normalize(self):
        raw={"extracted":[],"classifications":[{"status":"Confirmed","item":"Pages","phrase":"three pages","note":"Explicit"}],"vague":[],"brief":[["Scope","Three pages"]],"checklist":[],"questions":[]}
        result=_normalize(raw,"Need three pages")
        self.assertEqual(result["original"],"Need three pages")
        self.assertEqual(result["classifications"][0]["status"],"Confirmed")
    def test_missing_key(self):
        with patch.dict(os.environ,{"GEMINI_API_KEY":""}):
            with self.assertRaises(AIConfigurationError): analyze_with_gemini("Make a website")
    def test_empty_request(self):
        with self.assertRaises(ValueError): analyze_with_gemini("  ")

if __name__=='__main__': unittest.main()
