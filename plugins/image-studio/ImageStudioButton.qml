import QtQuick

Loader {
    id: control
    required property var api
    property string text: ""
    property string accessibleName: text
    readonly property Item button: item
    signal clicked()
    width: Math.max(68, metrics.advanceWidth + 24)
    height: 32
    sourceComponent: api.controls.button
    TextMetrics {
        id: metrics
        text: control.text
        font.family: control.api.fontFamily
        font.pixelSize: control.api.bodySize
    }
    onLoaded: {
        item.text = Qt.binding(() => control.text);
        item.available = Qt.binding(() => control.enabled);
        button.Accessible.role = Accessible.Button;
        button.Accessible.name = Qt.binding(() => control.accessibleName);
        button.Accessible.pressAction.connect(() => { if (control.enabled) control.clicked(); });
        item.clicked.connect(() => control.clicked());
    }
}
