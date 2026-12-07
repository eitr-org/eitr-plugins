import QtQuick
import "ImageStudioState.js" as State
import "Strings.js" as Strings

Column {
    id: card
    required property var api
    required property var snapshot
    required property var progress
    property bool available: true
    readonly property bool downloading: progress.state === "downloading"
    readonly property bool enoughSpace: !!snapshot && snapshot.free >= snapshot.required
    readonly property int percent: State.percent(progress)
    signal requested(string action)
    spacing: 10

    ImageStudioText {
        api: card.api; width: parent.width
        text: Strings.tr("Images are made on this PC. Nothing is uploaded. Download the required files to get started.")
    }
    ImageStudioText {
        api: card.api; width: parent.width
        text: card.snapshot ? card.snapshot.model + " (Tongyi-MAI) · Apache 2.0" : ""
    }
    ImageStudioText {
        api: card.api; width: parent.width; caption: true
        text: card.snapshot ? Strings.tr("%1 remaining to download · %2 free")
            .arg(State.size(card.snapshot.remaining)).arg(State.size(card.snapshot.free)) : ""
    }
    ImageStudioText {
        api: card.api; width: parent.width; caption: true
        readonly property var gpu: card.snapshot ? card.snapshot.gpu : null
        text: Strings.tr("Graphics memory") + " · " + (gpu && gpu.bytes
            ? (gpu.bytes / 1073741824).toFixed(1) + " GiB · " + gpu.name
            : Strings.tr("Unknown") + (gpu ? " · " + gpu.name : ""))
    }
    ImageStudioText {
        api: card.api; width: parent.width
        visible: !!card.snapshot && !!card.snapshot.gpu && card.snapshot.gpu.bytes > 0 && card.snapshot.gpu.bytes < 4000000000
        text: Strings.tr("Less than 4 GB of graphics memory. Generation may be slow.")
    }
    ImageStudioText {
        api: card.api; width: parent.width
        visible: !!card.snapshot && !card.enoughSpace && !card.downloading
        text: card.snapshot ? Strings.tr("Free at least %1 to download and keep 2 GB available.").arg(State.size(card.snapshot.required)) : ""
    }
    ImageStudioButton {
        api: card.api
        visible: !card.downloading
        enabled: card.available && card.enoughSpace
        text: Strings.tr("Download")
        onClicked: card.requested("download")
    }
    Column {
        width: parent.width
        spacing: 8
        visible: card.downloading
        ImageStudioText {
            api: card.api; width: parent.width
            text: Strings.tr("%1 · %2%").arg(Strings.tr(card.progress.phase || "Downloading")).arg(card.percent)
        }
        Rectangle {
            width: parent.width
            height: 5
            radius: height / 2
            color: Qt.alpha(card.api.foreground, 0.12)
            Rectangle {
                width: parent.width * card.percent / 100
                height: parent.height
                radius: parent.radius
                color: card.api.accent
            }
        }
        ImageStudioText {
            api: card.api; width: parent.width; caption: true
            text: Strings.tr("%1 of %2").arg(State.size(card.progress.completed || 0)).arg(State.size(card.progress.total || 0))
                + (card.progress.file ? "\n" + card.progress.file : "")
        }
        ImageStudioButton {
            api: card.api; text: Strings.tr("Cancel"); enabled: card.available
            onClicked: card.requested("cancel")
        }
    }
}
