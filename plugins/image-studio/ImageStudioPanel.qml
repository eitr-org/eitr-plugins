import QtQuick
import Quickshell.Io
import "ImageStudioState.js" as State
import "Strings.js" as Strings

Item {
    id: panel
    required property var api
    readonly property var snapshot: State.parse(api.dataText)
    readonly property var progress: snapshot ? snapshot.progress : ({})
    readonly property bool downloading: progress.state === "downloading"
    readonly property bool generating: progress.state === "generating"
    readonly property bool ready: !!snapshot && snapshot.ready && !downloading
    readonly property string latest: snapshot && snapshot.latest || ""
    readonly property var aspects: {
        const choices = snapshot && snapshot.aspects ? snapshot.aspects.map(value => ({
            value: value,
            label: value === "21:9" ? Strings.tr("21:9 ultrawide")
                : value === "32:9" ? Strings.tr("32:9 super ultrawide") : value
        })) : [];
        if (screenSize)
            choices.unshift({value: "screen", label: Strings.tr("Match my screen · %1").arg(screenSize.join(" × "))});
        return choices;
    }
    readonly property var sizes: snapshot && snapshot.sizes ? snapshot.sizes.map(value => ({
        value: value, label: value === "4k" ? "4K" : value
    })) : []
    readonly property string aspect: chosenAspect || (screenSize ? "screen" : "16:9")
    property string chosenAspect: ""
    property string size: "1440p"
    property var screenSize: null
    property bool screenChecked: false
    property string action: ""
    property string feedback: ""
    implicitWidth: 410
    implicitHeight: body.implicitHeight

    function scriptPath(name) {
        return decodeURIComponent(Qt.resolvedUrl(name).toString().replace(/^file:\/\//, ""));
    }

    function run(action, argumentsList) {
        if (operation.running) return;
        feedback = "";
        panel.action = action;
        operation.command = ["python3", "-B", scriptPath("action.py"), action].concat(argumentsList);
        operation.running = true;
    }

    function jobFeedback() {
        const operation = progress.operation === "downloading" ? Strings.tr("Download") : Strings.tr("Generation");
        if (progress.state === "failed")
            return Strings.tr("%1 failed. %2").arg(operation).arg(progress.error || Strings.tr("Please retry."));
        if (progress.state === "cancelled")
            return Strings.tr("%1 cancelled.").arg(operation);
        if (progress.state === "interrupted")
            return Strings.tr("%1 interrupted. You can retry.").arg(operation);
        return "";
    }

    Component.onCompleted: screenProbe.running = true

    Process {
        id: screenProbe
        command: ["python3", "-B", panel.scriptPath("status.py"), "--screen"]
        stdout: StdioCollector { id: screenResult }
        stderr: StdioCollector {}
        onExited: exitCode => {
            if (exitCode === 0) {
                try {
                    panel.screenSize = JSON.parse(screenResult.text);
                } catch (error) { }
            }
            panel.screenChecked = true;
        }
    }

    Process {
        id: operation
        stdout: StdioCollector { id: result }
        stderr: StdioCollector {}
        onExited: exitCode => {
            let response = {};
            try { response = JSON.parse(result.text); } catch (error) { }
            if (exitCode !== 0 || !response.ok)
                panel.feedback = response.error || Strings.tr("Image Studio could not complete that action.");
            if (panel.api.observed) panel.api.runDataCommand();
        }
    }

    Column {
        id: body
        width: parent.width
        spacing: 14

        ImageStudioText { api: panel.api; heading: true; text: Strings.tr("Image Studio") }
        ImageStudioText {
            api: panel.api; width: parent.width; caption: true
            visible: !panel.snapshot || text !== ""
            text: panel.feedback || (panel.api.dataError ? Strings.tr("Image Studio status is unavailable.")
                : panel.snapshot ? panel.jobFeedback() : Strings.tr("Checking status…"))
        }
        ImageStudioDownload {
            width: parent.width
            visible: !!panel.snapshot && !panel.ready
            api: panel.api; snapshot: panel.snapshot; progress: panel.progress
            available: !operation.running
            onRequested: action => panel.run(action, [])
        }
        Column {
            id: form
            width: parent.width
            visible: panel.ready
            spacing: 10
            readonly property bool available: panel.screenChecked && !panel.generating && !operation.running

            Loader {
                id: promptField
                width: parent.width
                // The growing box shows long prompts in full; desktops without it get the
                // single-line field.
                readonly property bool multiline: !!panel.api.controls.textArea
                height: multiline && item ? item.implicitHeight : 34
                enabled: form.available
                sourceComponent: panel.api.controls.textArea || panel.api.controls.textField
                onLoaded: {
                    const generate = () => { if (generateButton.enabled) generateButton.clicked(); };
                    item.placeholderText = Strings.tr("Describe the image you want to make");
                    if (multiline) {
                        item.submitted.connect(generate);
                    } else {
                        item.maximumLength = 4096;
                        item.accepted.connect(generate);
                    }
                }
            }
            Loader {
                width: parent.width
                sourceComponent: panel.api.controls.dropdown
                onLoaded: {
                    item.floatingLabel = Strings.tr("Aspect ratio");
                    item.helperText = Strings.tr("Choose the proportions of the image.");
                    item.available = Qt.binding(() => form.available);
                    item.choices = Qt.binding(() => panel.aspects);
                    item.current = Qt.binding(() => panel.aspect);
                    item.chosen.connect(value => panel.chosenAspect = value);
                }
            }
            Loader {
                width: parent.width
                visible: panel.aspect !== "screen"
                sourceComponent: panel.api.controls.dropdown
                onLoaded: {
                    item.floatingLabel = Strings.tr("Size");
                    item.helperText = Strings.tr("Sizes above your graphics card’s limit are made smaller and then enlarged. This takes longer.");
                    item.available = Qt.binding(() => form.available);
                    item.choices = Qt.binding(() => panel.sizes);
                    item.current = Qt.binding(() => panel.size);
                    item.chosen.connect(value => panel.size = value);
                }
            }
            ImageStudioButton {
                id: generateButton
                api: panel.api
                visible: !panel.generating
                enabled: form.available && !!promptField.item && promptField.item.text.trim() !== ""
                text: Strings.tr("Generate")
                onClicked: panel.run("generate", [panel.aspect,
                    panel.aspect === "screen" ? panel.screenSize.join("x") : panel.size,
                    promptField.item.text.trim()])
            }
        }
        Row {
            spacing: 8
            visible: panel.generating
            ImageStudioButton {
                api: panel.api; text: Strings.tr("Cancel"); enabled: !operation.running
                onClicked: panel.run("cancel", [])
            }
            ImageStudioText {
                api: panel.api; anchors.verticalCenter: parent.verticalCenter
                text: panel.progress.phase === "enlarging" ? State.enlargingDetail(panel.progress)
                    : panel.progress.step > 0
                    ? Strings.tr("Generating · Step %1 of %2").arg(panel.progress.step).arg(panel.progress.steps)
                    : Strings.tr("Generating…")
            }
        }
        Row {
            spacing: 8
            visible: panel.ready
            ImageStudioButton {
                api: panel.api; text: Strings.tr("Open image")
                enabled: panel.latest !== "" && !operation.running
                onClicked: panel.run("open-image", [])
            }
            ImageStudioButton {
                api: panel.api; text: Strings.tr("Open folder"); enabled: !operation.running
                onClicked: panel.run("open-folder", [])
            }
        }
    }
}
