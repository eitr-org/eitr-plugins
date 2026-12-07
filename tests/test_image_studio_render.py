"""Capture Image Studio with real Eitr controls and an inert, offscreen host."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from test_image_studio import load

ROOT = Path(__file__).resolve().parents[1]
BAR = Path(os.environ.get('EITR_CHECKOUT', ROOT.parent / 'eitr')) / 'quickshell/desktop-bar'
PLUGIN = ROOT / 'plugins/image-studio'
spec = importlib.util.spec_from_file_location('image_studio_layout_render', BAR / 'tests/layout_render.py')
rendering = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rendering)

PROMPT = ('A lone Norse warrior standing on a cliff edge above a frozen fjord at night, green aurora borealis rippli'
          'ng across the sky, bold black ink contours, flat limited colors, deep black negative space, wide cinematic composition')
CAPTURES = ['first-run', 'low-disk', 'downloading', 'upgrade', 'match-screen', 'ready', 'generating',
            'enlarging', 'enlarging-tiles', 'no-images', 'screen-fallback']

FAKE_HYPRCTL = """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

log = Path(os.environ['EITR_TEST_MONITOR_LOG'])
seen = log.exists()
with log.open('a') as stream:
    stream.write(' '.join(sys.argv[1:]) + '\\n')
if seen:
    raise SystemExit(1)
print(json.dumps([dict(width=3840, height=2160, focused=False, transform=0),
                  dict(width=2560, height=1440, focused=True, transform=0)]))
"""

FAKE_ACTION = """import json
import os
import sys

with open(os.environ['EITR_TEST_ACTION_LOG'], 'a') as stream:
    stream.write(json.dumps(sys.argv[1:]) + '\\n')
print('{"ok": true}')
"""


@unittest.skipUnless(shutil.which('quickshell'), 'Quickshell required for offscreen rendering')
class ImageStudioRenderTests(unittest.TestCase):
    def test_panel_states(self):
        from PIL import Image

        output = Path(os.environ.get('EITR_IMAGE_STUDIO_RENDERS', ROOT.parent / 'shots'))
        output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            rendering.copy_runtime(folder / 'runtime')
            shutil.copytree(PLUGIN, folder / 'plugin')
            (folder / 'plugin/action.py').write_text(FAKE_ACTION)
            binary = folder / 'bin/hyprctl'
            binary.parent.mkdir()
            binary.write_text(FAKE_HYPRCTL)
            binary.chmod(0o700)
            monitor_log, action_log = folder / 'monitor.log', folder / 'action.log'
            images = ['2026-12-01_09-00-00_300.png']
            fixture = '''import QtQuick
import Quickshell
import "runtime" as Eitr
import "plugin" as Plugin
ShellRoot {
    id: root
    property int step: 0
    readonly property string stage: captures[step]
    property bool light: stage === "ready"
    property var images: IMAGES
    property var captures: CAPTURES
    readonly property var panelApi: api
    readonly property bool ready: step >= captures.indexOf("match-screen")
    readonly property bool lowDisk: stage === "low-disk"
    readonly property bool upgrade: stage === "upgrade"
    property var sample: ({
        ready: root.ready, model: "Z-Image Turbo", remaining: upgrade ? 67040989 : 6806089130,
        required: upgrade ? 2067040989 : 8806089130,
        free: lowDisk ? 5300000000 : 161212450000,
        gpu: lowDisk ? {name:"Radeon",bytes:3221225472} : {name:"GeForce RTX 3070",bytes:8589934592},
        aspects: ASPECTS, sizes: SIZES,
        latest: root.ready && stage !== "no-images" ? root.images[0] : "",
        progress: stage === "downloading" ? {state:"downloading", operation:"downloading", completed:2900000000,
            total:6806089130, phase:"Downloading", file:"z_image_turbo-Q4_K.gguf"}
            : stage === "generating" ? {state:"generating", operation:"generating", step:3, steps:8}
            : stage === "enlarging" ? {state:"generating", operation:"generating", phase:"enlarging", step:8, steps:8}
            : stage === "enlarging-tiles" ? {state:"generating", operation:"generating", phase:"enlarging", tile:7, tiles:20}
            : ({})
    })
    QtObject {
        id: api
        property color foreground: root.light ? "#203b30" : "#e6f1e9"
        property color background: root.light ? "#f3f8f1" : "#10231c"
        property color accent: root.light ? "#32644c" : "#68aa87"
        property string fontFamily: Eitr.DesktopFonts.family
        property int headingSize: 16
        property int bodySize: 13
        property int captionSize: 12
        property int radius: 8
        property bool observed: true
        property string detail: ""
        property string dataText: JSON.stringify(root.sample)
        property string dataError: ""
        property var controls: ({button: button, textField: field, dropdown: dropdown})
        function runDataCommand() {}
    }
    Component { id: button; Eitr.PanelButton {foreground:api.foreground; text:""} }
    Component { id: field; Eitr.PanelTextField {foreground:api.foreground; accent:api.accent} }
    Component { id: dropdown; Eitr.ChoiceDropdown {foreground:api.foreground; background:api.background; gold:api.accent} }
    FloatingWindow {
        visible: true
        implicitWidth: 470
        implicitHeight: 680
        color: api.background
        Rectangle {
            id: canvas
            width: 468
            height: (fallback.item || panel).implicitHeight + 80
            color: api.background
            Plugin.ImageStudioBarIcon {x:16; y:12; width:24; height:24; api:api}
            Text {
                x: 48; y: 16
                text: "Image Studio" + (api.detail ? " · " + api.detail : "")
                color: api.foreground; font.family: api.fontFamily; font.pixelSize: 13
            }
            Plugin.ImageStudioPanel {
                id: panel
                x: 16; y: 53; width: 436; height: implicitHeight
                api: api
                visible: !fallback.active
            }
            Loader {
                id: fallback
                x: 16; y: 53; width: 436
                active: root.stage === "screen-fallback"
                sourceComponent: Plugin.ImageStudioPanel {api: root.panelApi}
            }
        }
    }

    function find(item, matches) {
        if (matches(item))
            return item;
        for (const child of item.children || []) {
            const found = find(child, matches);
            if (found) return found;
        }
        return null;
    }

    function control(item, label) {
        return find(item, child => child instanceof Plugin.ImageStudioButton && child.accessibleName === label && child.visible);
    }

    function findDropdown(item, label) {
        return find(item, child => child.floatingLabel === label && child.visible);
    }

    function text(item, label) {
        return find(item, child => child instanceof Plugin.ImageStudioText && child.text === label && child.visible);
    }

    function verify() {
        const aspect = findDropdown(panel, "Aspect ratio");
        const size = findDropdown(panel, "Size");
        switch (stage) {
        case "first-run":
            return control(panel, "Download")?.enabled;
        case "low-disk":
            return control(panel, "Download")?.enabled === false;
        case "downloading":
            return api.detail === "Downloading 42%";
        case "upgrade":
            return control(panel, "Download")?.enabled
                && text(panel, "67.0 MB remaining to download · 161.2 GB free");
        case "match-screen": {
            const field = find(panel, child => child.placeholderText === "Describe the image you want to make");
            field.text = "A lone Norse warrior standing on a cliff edge above a frozen fjord at night, green aurora borealis rippling across the sky, bold black ink contours, flat limited colors, deep black negative space, wide cinematic composition";
            return control(panel, "Generate")?.enabled && aspect.current === "screen" && !size
                && aspect.choices[0].label === "Match my screen · 2560 × 1440";
        }
        case "ready": {
            if (aspect.current !== "32:9" || aspect.choices[6].label !== "32:9 super ultrawide"
                    || size.current !== "1440p" || size.choices.map(choice => choice.label).join(",") !== "1080p,1440p,4K"
                    || !size.helperText.includes("enlarged") || !control(panel, "Open image")?.enabled
                    || !control(panel, "Open folder")?.enabled)
                return false;
            size.commit(2);
            return control(panel, "Generate")?.enabled && size.current === "4k";
        }
        case "generating":
            return api.detail === "Generating" && text(panel, "Generating · Step 3 of 8");
        case "enlarging":
            return api.detail === "Enlarging" && text(panel, "Enlarging") && control(panel, "Cancel")?.enabled;
        case "enlarging-tiles":
            return api.detail === "Enlarging · Tile 7 of 20" && text(panel, api.detail);
        case "no-images":
            return control(panel, "Open image")?.enabled === false && control(panel, "Open folder")?.enabled;
        case "screen-fallback": {
            const fallbackAspect = findDropdown(fallback.item, "Aspect ratio");
            return fallback.item.screenChecked && fallbackAspect.current === "16:9"
                && fallbackAspect.choices.every(choice => choice.value !== "screen")
                && findDropdown(fallback.item, "Size").current === "1440p";
        }
        }
        return false;
    }

    Timer {
        interval: 450
        repeat: true
        running: true
        onTriggered: {
            if (!root.verify()) {
                console.error("Unexpected panel state " + root.stage);
                Qt.quit();
                return;
            }
            canvas.grabToImage(function(result) {
                if (!result.saveToFile(OUTPUT + "/image-studio-" + root.stage + ".png"))
                    throw new Error("Panel capture failed");
                if (root.stage === "match-screen") {
                    root.control(panel, "Generate").item.clicked();
                    const aspect = root.findDropdown(panel, "Aspect ratio");
                    aspect.commit(aspect.choices.findIndex(choice => choice.value === "32:9"));
                }
                if (root.stage === "ready")
                    root.control(panel, "Generate").item.clicked();
                if (root.stage === "no-images")
                    root.control(panel, "Open folder").item.clicked();
                if (root.stage === "enlarging-tiles")
                    root.control(panel, "Open image").item.clicked();
                if (root.stage === "screen-fallback") {
                    console.log("IMAGE_STUDIO_RENDER_OK");
                    Qt.quit();
                    return;
                }
                root.step++;
            });
        }
    }
}
'''
            recipe = load('recipe')
            for token, value in (('IMAGES', images), ('CAPTURES', CAPTURES),
                                 ('ASPECTS', list(recipe.TARGETS)), ('SIZES', recipe.SIZES),
                                 ('OUTPUT', str(output.resolve()))):
                fixture = fixture.replace(token, json.dumps(value))
            if (BAR / 'components/PanelTextArea.qml').exists():
                fixture = fixture.replace('textField: field,', 'textField: field, textArea: area,').replace(
                    '    Component { id: field;',
                    '    Component { id: area; Eitr.PanelTextArea {foreground:api.foreground; accent:api.accent} }\n'
                    '    Component { id: field;')
            path = folder / 'ImageStudioRender.qml'
            path.write_text(fixture)
            environment = rendering.render_environment(folder)
            environment.update(PATH=str(binary.parent) + os.pathsep + environment['PATH'],
                               EITR_TEST_MONITOR_LOG=str(monitor_log), EITR_TEST_ACTION_LOG=str(action_log))
            exit_code, log = rendering.render(path, environment, 20)
            self.assertEqual(exit_code, 0, log)
            self.assertIn('IMAGE_STUDIO_RENDER_OK', log)
            self.assertEqual(monitor_log.read_text().splitlines(), ['monitors -j', 'monitors -j'])
            self.assertEqual([json.loads(line) for line in action_log.read_text().splitlines()],
                             [['generate', 'screen', '2560x1440', PROMPT],
                              ['generate', '32:9', '4k', PROMPT], ['open-image'], ['open-folder']])
            for problem in ('QML error', 'ReferenceError', 'TypeError', 'Binding loop', 'Unable to assign', 'Could not create'):
                self.assertNotIn(problem, log)
            for capture in CAPTURES:
                with Image.open(output / f'image-studio-{capture}.png') as image:
                    self.assertGreater(image.height, 190)
                    self.assertGreater(len(image.convert('RGB').getcolors(image.width * image.height)), 4)
