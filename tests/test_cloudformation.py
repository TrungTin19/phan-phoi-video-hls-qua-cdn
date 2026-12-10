import unittest

from infra.cloudfront.build_field_package import template


class CloudFormationTemplateTests(unittest.TestCase):
    def test_cache_policies_by_hls_configuration(self):
        resources = template()["Resources"]
        distribution = next(
            item for item in resources.values()
            if item["Type"] == "AWS::CloudFront::Distribution"
        )
        behaviors = distribution["Properties"]["DistributionConfig"]["CacheBehaviors"]
        policies = {
            item["PathPattern"]["Fn::Sub"]: item["CachePolicyId"]
            for item in behaviors
        }

        self.assertEqual(
            policies["/hls/${MediaVersion}/A/*"],
            "4135ea2d-6df8-44a3-9df3-4b5a84be39ad",
        )
        for case in ("B", "C"):
            with self.subTest(case=case):
                self.assertEqual(
                    policies[f"/hls/${{MediaVersion}}/{case}/*"],
                    {"Ref": "WarmPolicy"},
                )


if __name__ == "__main__":
    unittest.main()
