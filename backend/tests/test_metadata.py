import json
from pathlib import Path

from argus.ingestion.metadata import collect


def test_wordpress_plugin(tmp_path: Path) -> None:
    (tmp_path / "my-plugin.php").write_text(
        "<?php\n/*\n * Plugin Name: Demo\n * Version: 2.3.4\n * Requires PHP: 8.0\n */\n"
    )
    (tmp_path / "inc").mkdir()
    (tmp_path / "inc" / "a.php").write_text("<?php echo 1;")
    (tmp_path / "LICENSE").write_text("GNU GENERAL PUBLIC LICENSE\n   Version 2, June 1991")
    meta = collect(tmp_path)
    assert meta.framework == "wordpress-plugin"
    assert meta.release_version == "2.3.4"
    assert meta.php_version_constraint == ">=8.0"
    assert meta.php_file_count == 2
    assert meta.primary_language == "PHP"
    assert meta.license == "GPL-2.0"


def test_laravel_composer(tmp_path: Path) -> None:
    (tmp_path / "composer.json").write_text(
        json.dumps(
            {
                "name": "acme/app",
                "type": "project",
                "license": "MIT",
                "require": {"php": "^8.2", "laravel/framework": "^11.0"},
            }
        )
    )
    (tmp_path / "composer.lock").write_text("{}")
    (tmp_path / "app.php").write_text("<?php")
    meta = collect(tmp_path)
    assert meta.framework == "laravel"
    assert meta.php_version_constraint == "^8.2"
    assert meta.license == "MIT"
    assert meta.composer is not None and meta.composer["has_lockfile"] is True
    assert meta.composer["name"] == "acme/app"


def test_no_framework_and_non_php(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("print(1)\n" * 50)
    (tmp_path / "data.json").write_text("{}" * 1000)
    meta = collect(tmp_path)
    assert meta.framework is None
    assert meta.primary_language == "Python"  # JSON is never primary
    assert meta.php_file_count == 0
    assert meta.license is None


def test_malformed_composer_is_recorded_not_fatal(tmp_path: Path) -> None:
    (tmp_path / "composer.json").write_text("{not json")
    meta = collect(tmp_path)
    assert meta.composer is not None and "error" in meta.composer


def test_oversized_composer(tmp_path: Path) -> None:
    (tmp_path / "composer.json").write_text(json.dumps({"description": "x" * 5000}))
    meta = collect(tmp_path, max_file_bytes=1000)
    assert meta.composer == {"error": "composer.json exceeds size limit"}


def test_symlinks_are_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "composer.json").write_text(json.dumps({"require": {"laravel/framework": "*"}}))
    root = tmp_path / "root"
    root.mkdir()
    (root / "composer.json").symlink_to(outside / "composer.json")
    (root / "linked-dir").symlink_to(outside)
    meta = collect(root)
    assert meta.composer is None
    assert meta.framework is None


def test_magento_and_drupal(tmp_path: Path) -> None:
    (tmp_path / "registration.php").write_text("<?php ComponentRegistrar::register();")
    assert collect(tmp_path).framework == "magento-module"
    d = tmp_path / "d"
    d.mkdir()
    (d / "mymod.info.yml").write_text("name: x\ntype: module\n")
    assert collect(d).framework == "drupal-module"
