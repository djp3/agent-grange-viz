from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_debian_package_declares_desktop_runtime_dependencies():
    control = (ROOT / "debian/control").read_text()
    for dependency in ("python3-gi", "gir1.2-gtk-4.0", "gir1.2-vte-3.91"):
        assert dependency in control


def test_debian_package_registers_desktop_entry_and_icon():
    desktop = (ROOT / "debian/agent-grange-viz.desktop").read_text()
    assert "Exec=agent-grange-viz" in desktop
    assert "Icon=agent-grange-viz" in desktop
    install = (ROOT / "debian/install").read_text()
    assert "agent-grange-viz.desktop usr/share/applications" in install
    assert "agent-grange-viz.png usr/share/icons/hicolor/1024x1024/apps" in install


def test_linux_package_build_uses_linux_core_and_not_macos_signing():
    rules = (ROOT / "debian/rules").read_text()
    assert "pyinstaller" in rules.lower()
    assert "agent-grange-viz-core" in rules
    assert "build_app.sh" not in rules
    assert "sign_app.sh" not in rules
    assert "release.sh" not in rules


def test_debian_rules_stage_core_after_dh_prep():
    rules = (ROOT / "debian/rules").read_text()
    assert "--distpath build/linux/core-dist" in rules
    assert "install -d debian/tmp" in rules
    assert "cp -a build/linux/core-dist/agent-grange-viz-core debian/tmp/" in rules
    assert rules.index("install -d debian/tmp") < rules.index("cp -a build/linux/core-dist/agent-grange-viz-core debian/tmp/")


def test_debian_install_preserves_the_pyinstaller_onedir_layout():
    install = (ROOT / "debian/install").read_text()
    assert "agent-grange-viz-core/* usr/lib/agent-grange-viz/agent-grange-viz-core" in install


def test_launcher_source_does_not_shadow_debhelper_package_stage():
    assert not (ROOT / "debian/agent-grange-viz").is_file()
    assert (ROOT / "linux/agent-grange-viz").is_file()


def test_linux_launcher_uses_installed_core_path():
    launcher = (ROOT / "linux/agent-grange-viz").read_text()
    assert "/usr/lib/agent-grange-viz/agent_grange_viz_linux.py" in launcher
    assert "/usr/lib/agent-grange-viz/agent-grange-viz-core/agent-grange-viz-core" in launcher
