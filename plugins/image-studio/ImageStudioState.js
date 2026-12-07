.pragma library
.import "Strings.js" as Strings

function parse(value) {
    try {
        const snapshot = JSON.parse(value);
        return snapshot && snapshot.progress ? snapshot : null;
    } catch (error) {
        return null;
    }
}

function size(bytes) {
    return bytes >= 1000000000 ? (bytes / 1000000000).toFixed(1) + " GB"
        : bytes >= 1000000 ? (bytes / 1000000).toFixed(1) + " MB"
        : bytes + " B";
}

function percent(progress) {
    return progress.total > 0 ? Math.max(0, Math.min(100, Math.floor(100 * progress.completed / progress.total))) : 0;
}

function enlargingDetail(progress) {
    return progress.tiles > 0
        ? Strings.tr("Enlarging · Tile %1 of %2").arg(progress.tile).arg(progress.tiles)
        : Strings.tr("Enlarging");
}
