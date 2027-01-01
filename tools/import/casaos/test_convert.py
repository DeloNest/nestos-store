import sys
import tempfile
import unittest
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))
import convert  # noqa: E402
import validate_store  # noqa: E402

DIGEST = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"


class CasaOsConverterTest(unittest.TestCase):
    def test_converts_metadata_and_strips_x_casaos(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            src = root / "src"
            src.mkdir()
            (src / "docker-compose.yml").write_text(
                "name: Demo\n"
                "services:\n"
                "  demo:\n"
                f"    image: example/demo@sha256:{DIGEST}\n"
                "    ports:\n"
                "      - \"8080:80\"\n"
                "    volumes:\n"
                "      - \"/DATA/AppData/demo/config:/config\"\n"
                "x-casaos:\n"
                "  store_app_id: demo\n"
                "  title:\n"
                "    en_us: Demo App\n"
                "  description:\n"
                "    en_us: A demo CasaOS app.\n"
                "  developer: Example\n"
                "  source: https://example.invalid/demo\n"
                "  architectures: [amd64, arm64]\n"
                "  port_map: \"8080\"\n",
                encoding="utf-8",
            )
            out = root / "apps" / "demo"
            app = convert.convert_app(src, out)
            self.assertEqual(app["id"], "demo")
            self.assertEqual(app["image"], f"example/demo@sha256:{DIGEST}")
            self.assertEqual(app["name"]["en"], "Demo App")
            compose = yaml.safe_load((out / "compose.yaml").read_text())
            self.assertNotIn("x-casaos", compose)
            self.assertEqual(
                compose["services"]["demo"]["volumes"][0],
                "${APP_DATA}/config:/config",
            )
            validate_store.validate_app(out)
            self.assertFalse((out / "docker-compose.yml").exists())


if __name__ == "__main__":
    unittest.main()
