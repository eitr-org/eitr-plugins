import QtQuick

Text {
    required property var api
    property bool caption: false
    property bool heading: false
    color: api.foreground
    opacity: caption ? 0.72 : 1
    font.family: api.fontFamily
    font.pixelSize: heading ? api.headingSize : caption ? api.captionSize : api.bodySize
    font.bold: heading
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
}
