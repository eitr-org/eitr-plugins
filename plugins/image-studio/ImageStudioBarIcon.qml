import QtQuick
import "ImageStudioState.js" as State
import "Strings.js" as Strings

Item {
    id: root
    required property var api
    readonly property var snapshot: State.parse(api.dataText)
    readonly property var progress: snapshot ? snapshot.progress : ({})
    readonly property string detail: progress.state === "downloading"
        ? Strings.tr("Downloading %1%").arg(State.percent(progress))
        : progress.state === "generating"
            ? (progress.phase === "enlarging" ? State.enlargingDetail(progress) : Strings.tr("Generating"))
            : ""
    implicitWidth: 24
    implicitHeight: 24
    Accessible.name: Strings.tr("Image Studio")
    Accessible.description: detail
    onDetailChanged: api.detail = detail
    Component.onCompleted: api.detail = detail

    Text {
        anchors.centerIn: parent
        text: "\u{F02E9}"
        color: root.api.foreground
        font.family: root.api.fontFamily
        font.pixelSize: 15
    }
    Rectangle {
        visible: root.detail !== ""
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 3
        width: 6
        height: 6
        radius: 3
        color: root.api.accent
        border.width: 1
        border.color: root.api.background
    }
}
