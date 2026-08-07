from __future__ import annotations

import unittest

from web.main import app


class ChineseOpenApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.openapi_schema = None
        cls.schema = app.openapi()

    def test_every_operation_has_chinese_documentation(self):
        for path_item in self.schema["paths"].values():
            for method, operation in path_item.items():
                if method not in {"get", "post", "put", "patch", "delete"}:
                    continue
                self.assertTrue(operation["summary"])
                self.assertTrue(operation["description"])
                self.assertNotRegex(operation["summary"], r"\b(List|Get|Set|Create|Update|Delete)\b")
                for parameter in operation.get("parameters", []):
                    self.assertTrue(parameter.get("description"))

    def test_request_model_fields_have_descriptions(self):
        schemas = self.schema["components"]["schemas"]
        for component in schemas.values():
            for prop in component.get("properties", {}).values():
                self.assertTrue(prop.get("description"))

    def test_market_data_response_fields_are_documented(self):
        job_schema = self.schema["components"]["schemas"]["MarketDataJobOut"]
        self.assertIn("同步任务", job_schema["properties"]["id"]["description"])
        response = self.schema["paths"]["/api/v1/market-data/jobs/{job_id}"]["get"]
        self.assertEqual(response["responses"]["200"]["description"], "请求成功")

    def test_validation_response_matches_real_chinese_error_shape(self):
        operation = self.schema["paths"]["/api/v1/market-data/backfill"]["post"]
        response_schema = operation["responses"]["422"]["content"][
            "application/json"]["schema"]
        self.assertEqual(
            response_schema["$ref"],
            "#/components/schemas/ApiValidationError",
        )
        schemas = self.schema["components"]["schemas"]
        for name in ("loc", "msg", "type", "input", "ctx"):
            self.assertTrue(
                schemas["ApiValidationIssue"]["properties"][name]["description"])


if __name__ == "__main__":
    unittest.main()
