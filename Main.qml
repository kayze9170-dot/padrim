import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes

ApplicationWindow {
    id: win
    required property var backend
    width: 1080
    height: 724
    minimumWidth: 820
    minimumHeight: 590
    title: "PadRim"
    visible: true
    property var theme: ({})
    color: theme.background || "#111518"
    readonly property color ink: theme.foreground || "#e3e8eb"
    readonly property color dim: Qt.tint(color, Qt.alpha(ink, 0.78))
    readonly property color line: Qt.tint(color, Qt.alpha(ink, 0.17))
    readonly property color panel: Qt.tint(color, Qt.alpha(ink, 0.048))
    readonly property bool light: theme.mode === "light"
    readonly property var hues: light ? ["#00665b", "#985000", "#3557ad", "#7543aa"] : ["#69debd", "#f3bd73", "#88b4ff", "#c9a7ff"]
    readonly property var sides: ["right", "left", "bottom", "top"]
    readonly property var names: ["Правый край", "Левый край", "Нижний край", "Верхний край"]
    readonly property var actions: ["off", "volume", "brightness", "tracks", "pause"]
    readonly property var titles: ["Отключено", "Громкость", "Яркость", "Переключение треков", "Пуск / пауза"]
    property var devices: []
    property int deviceIndex: -1
    property var config: backend.initial()
    property int side: 0
    property var zone: config.zones[sides[side]]
    readonly property color accent: hues[0]
    readonly property color selectedColor: hues[side]
    readonly property color fieldColor: Qt.tint(color, Qt.alpha(ink, 0.09))
    readonly property bool compact: width < 980 || height < 680
    readonly property int gutter: compact ? 18 : 28
    readonly property var icons: ["off", "volume", "sun", "tracks", "pause"]
    property bool connecting: true
    font.family: "Adwaita Sans"
    property bool analog: zone.action === "volume" || zone.action === "brightness"
    property bool control: false
    property bool online: false
    property bool dirty: false
    property bool autoStart: false
    property bool saving: false
    property var pendingSave
    onClosing: event => { event.accepted = !saving; }
    property string errorText: ""
    property string notice: ""
    property var reading: ({
            points: [],
            status: "Ожидание касания",
            edge: "",
            result: ""
        })
    property var trails: []
    palette.window: color
    palette.windowText: ink
    palette.text: ink
    palette.button: panel
    palette.buttonText: ink
    palette.base: panel
    palette.highlight: accent
    palette.highlightedText: color
    font.pixelSize: 14
    function restart() {
        debounce.stop();
        connecting = true;
        online = false;
        errorText = "";
        trails = [];
        reading = {
            points: [],
            status: "Ожидание касания",
            edge: "",
            result: ""
        };
        trace.requestPaint();
        backend.start(deviceIndex, JSON.stringify(config), control);
    }
    function scan(initial = false) {
        let selected = devices[deviceIndex];
        devices = backend.scan();
        let next = -1;
        if (initial) {
            if (config.identity) {
                const matches = devices.filter(d => d.identity === config.identity);
                if (matches.length === 1)
                    next = devices.indexOf(matches[0]);
            } else if (config.path) {
                next = devices.findIndex(d => d.path === config.path);
            } else if (devices.length === 1) {
                next = 0;
            }
        } else if (selected) {
            next = devices.findIndex(d => d.identity === selected.identity && d.instance === selected.instance);
        }
        if (next < 0)
            control = false;
        deviceIndex = next;
        restart();
    }
    function edit(key, value) {
        let copy = JSON.parse(JSON.stringify(config));
        copy.zones[sides[side]][key] = value;
        config = copy;
        changedSettings();
    }
    function changedSettings() {
        dirty = true;
        notice = "";
        if (control) {
            control = false;
            backend.close();
        }
        debounce.restart();
    }
    function apply() {
        if (saving)
            return;
        pendingSave = Object.assign({}, config, {
            path: devices[deviceIndex]?.path || config.path || "",
            identity: devices[deviceIndex]?.identity || config.identity || ""
        });
        feedback.stop();
        saving = true;
        notice = "Сохранение…";
        backend.apply(JSON.stringify(pendingSave), autoStart);
    }
    Component.onCompleted: {
        backend.refresh_theme();
        config = backend.load();
        autoStart = backend.startupEnabled();
        notice = config.warning || "";
        scan(true);
    }
    Timer {
        id: feedback
        interval: 2500
        onTriggered: notice = ""
    }
    Timer {
        id: debounce
        interval: 160
        onTriggered: win.restart()
    }
    Shortcut {
        sequences: [StandardKey.Save]
        onActivated: win.apply()
    }
    Connections {
        target: win.backend
        function onSaved(message, enabled) {
            win.saving = false;
            win.autoStart = enabled;
            win.notice = "";
            if (message) {
                win.errorText = message;
                return;
            }
            win.config = win.pendingSave;
            win.dirty = false;
            win.notice = enabled ? "После закрытия — в фоне" : "Настройки сохранены";
            feedback.restart();
            if (!win.online)
                win.scan();
        }
        function onDisconnected() {
            debounce.stop();
            win.control = false;
            win.devices = win.backend.scan();
            win.deviceIndex = -1;
        }
        function onColors(value) {
            win.theme = value;
        }
        function onState(connected, message) {
            if (connected && !win.online) {
                win.reading = {
                    points: [],
                    status: "Ожидание касания",
                    edge: "",
                    result: ""
                };
            }
            if (!connected && message)
                win.control = false;
            win.connecting = !connected && !message;
            win.online = connected;
            win.errorText = message;
            if (!connected) {
                win.trails = [];
                win.reading = {
                    points: [],
                    status: message ? "Устройство недоступно" : "Подключение…",
                    edge: "",
                    result: ""
                };
                trace.requestPaint();
            }
        }
        function onFrame(value) {
            if (!win.online)
                return;
            let previous = win.reading.points;
            win.reading = value;
            if (previous.length === value.points.length && value.points.every((p,i) =>
                p.key === previous[i].key && p.x === previous[i].x && p.y === previous[i].y))
                return;
            let now = Date.now();
            for (let point of value.points)
                win.trails.push({
                    t: now,
                    x: point.x,
                    y: point.y,
                    key: point.key
                });
            if (!fade.running) {
                trace.requestPaint();
                if (value.points.length)
                    fade.start();
            }
        }
    }
    component Txt: Label {
        color: win.ink
        font.pixelSize: 14
        verticalAlignment: Text.AlignVCenter
    }
    component Cmd: Button {
        id: btn
        property bool primary: false
        opacity: enabled ? 1 : 0.5
        implicitHeight: 38
        leftPadding: 15
        rightPadding: 15
        contentItem: Txt {
            text: btn.text
            horizontalAlignment: Text.AlignHCenter
            color: btn.primary ? win.color : win.ink
            font.weight: Font.Medium
        }
        background: Rectangle {
            radius: 8
            color: btn.primary ? win.accent : btn.hovered ? win.line : win.panel
            border.color: btn.visualFocus ? win.ink : btn.primary ? win.accent : win.line
            border.width: btn.visualFocus ? 2 : 1
            opacity: btn.down ? 0.7 : 1
        }
    }
    component Choice: ComboBox {
        id: box
        implicitHeight: 41
        property string symbol: ""
        leftPadding: symbol ? 41 : 12
        rightPadding: 32
        contentItem: Txt {
            id: choiceText
            text: box.displayText
            elide: Text.ElideRight
        }
        Glyph {
            visible: !!box.symbol
            symbol: box.symbol
            x: 12
            anchors.verticalCenter: parent.verticalCenter
            tint: win.selectedColor
        }
        indicator: Glyph {
            symbol: "chevron"
            x: box.width - 29
            anchors.verticalCenter: parent.verticalCenter
            tint: win.dim
        }
        ToolTip.visible: hovered && choiceText.truncated
        ToolTip.text: displayText
        background: Rectangle {
            color: win.panel
            radius: 8
            border.color: box.visualFocus ? win.accent : box.hovered ? win.dim : win.line
        }
        delegate: ItemDelegate {
            required property int index
            width: box.width - 8
            contentItem: Txt {
                text: box.textAt(index)
                elide: Text.ElideRight
            }
            background: Rectangle {
                color: box.highlightedIndex === index ? win.line : win.panel
            }
        }
        popup: Popup {
            y: box.height + 4
            width: box.width
            padding: 4
            implicitHeight: Math.min(300, contentItem.implicitHeight + 8)
            background: Rectangle {
                color: win.panel
                border.color: win.line
                radius: 8
            }
            contentItem: ListView {
                clip: true
                implicitHeight: contentHeight
                model: box.delegateModel
                currentIndex: box.highlightedIndex
            }
        }
    }
    component Tune: ColumnLayout {
        required property string caption
        required property string field
        property string suffix: "%"
        property int low: 1
        required property int high
        property int increment: 1
        Layout.fillWidth: true
        spacing: 2
        RowLayout {
            Layout.fillWidth: true
            Txt {
                text: caption
                Layout.fillWidth: true
            }
            Txt {
                text: win.zone[field] + suffix
                color: win.ink
                font.family: "Adwaita Mono"
                font.pixelSize: 13
                font.weight: Font.DemiBold
            }
        }
        Slider {
            id: slider
            Layout.fillWidth: true
            Accessible.name: caption
            implicitHeight: 22
            from: low
            to: high
            stepSize: increment
            snapMode: Slider.SnapAlways
            value: win.zone[field]
            onMoved: win.edit(field, Math.round(value))
            background: Rectangle {
                x: slider.leftPadding
                y: (slider.height - height) / 2
                width: slider.availableWidth
                height: 4
                radius: 2
                color: win.line
                Rectangle {
                    width: slider.visualPosition * parent.width
                    height: 4
                    radius: 2
                    color: win.selectedColor
                }
            }
            handle: Rectangle {
                x: slider.leftPadding + slider.visualPosition * (slider.availableWidth - width)
                y: (slider.height - height) / 2
                width: 15
                height: 15
                radius: 8
                color: win.selectedColor
                border.width: slider.visualFocus ? 3 : 1
                border.color: slider.visualFocus ? win.ink : win.selectedColor
            }
        }
    }
    component Toggle: CheckBox {
        id: toggle
        implicitHeight: 30
        property bool endAligned: true
        Layout.fillWidth: endAligned
        padding: 0
        spacing: 10
        indicator: Rectangle {
            x: toggle.endAligned ? toggle.width - width : 0
            implicitWidth: 34
            implicitHeight: 18
            radius: 9
            y: (toggle.height - height) / 2
            color: toggle.checked ? win.accent : win.line
            border.color: toggle.visualFocus ? win.ink : "transparent"
            Rectangle {
                width: 12
                height: 12
                radius: 6
                x: toggle.checked ? 19 : 3
                y: 3
                color: toggle.checked ? win.color : win.ink
            }
        }
        contentItem: Txt {
            text: toggle.text
            leftPadding: toggle.endAligned ? 0 : 44
        }
    }

    component Glyph: Shape {
        id: glyph
        property string symbol
        property color tint: win.ink
        implicitWidth: 20
        implicitHeight: 20
        readonly property var paths: ({
                chevron: "M5 8 L10 13 L15 8",
                refresh: "M16.5 8 A7 7 0 1 0 16 14 M16.5 3 L16.5 8 L11.5 8",
                volume: "M2 7 L5 7 L10 3 L10 17 L5 13 L2 13 Z M13 7 Q16 10 13 13 M16 4 Q21 10 16 16",
                sun: "M14 10 A4 4 0 1 1 6 10 A4 4 0 1 1 14 10 M10 1 L10 3 M10 17 L10 19 M1 10 L3 10 M17 10 L19 10 M3.6 3.6 L5 5 M15 15 L16.4 16.4 M3.6 16.4 L5 15 M15 5 L16.4 3.6",
                tracks: "M3 4 L3 16 M7 4 L14 10 L7 16 Z M17 4 L17 16",
                pause: "M4 4 L12 10 L4 16 Z M15 4 L15 16 M18 4 L18 16",
                off: "M18 10 A8 8 0 1 1 2 10 A8 8 0 1 1 18 10 M4.5 4.5 L15.5 15.5",
                pulse: "M1 10 L5 10 L8 3 L12 17 L15 10 L19 10",
                play: "M5 3 L16 10 L5 17 Z"
            })
        ShapePath {
            strokeWidth: 1.65
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            strokeColor: glyph.tint
            fillColor: "transparent"
            PathSvg {
                path: glyph.paths[glyph.symbol] || ""
            }
        }
    }
    onActiveFocusItemChanged: {
        let item = activeFocusItem;
        if (!item || !item.activeFocus || !scroll || !scroll.contentItem)
            return;
        let node = item;
        while (node && node !== settingsColumn)
            node = node.parent;
        if (!node)
            return;
        let y = item.mapToItem(settingsColumn, 0, 0).y;
        let area = scroll.contentItem as Flickable;
        if (!area)
            return;
        if (y < area.contentY)
            area.contentY = Math.max(0, y - 12);
        if (y + item.height > area.contentY + scroll.height)
            area.contentY = Math.min(area.contentHeight - scroll.height, y + item.height - scroll.height + 12);
    }
    component Divider: Rectangle {
        Layout.fillWidth: true
        implicitHeight: 1
        color: win.line
    }
    component Heading: Txt {
        font.pixelSize: 19
        font.weight: Font.DemiBold
    }
    component EdgeTab: AbstractButton {
        id: tab
        required property int index
        property bool chosen: win.side === index
        Keys.onLeftPressed: {
            win.side = (index + 3) % 4;
            tabs.itemAt(win.side).forceActiveFocus(Qt.TabFocusReason);
        }
        Keys.onRightPressed: {
            win.side = (index + 1) % 4;
            tabs.itemAt(win.side).forceActiveFocus(Qt.TabFocusReason);
        }
        Layout.fillWidth: true
        Layout.preferredWidth: 70
        implicitHeight: 61
        text: ["Справа", "Слева", "Снизу", "Сверху"][index]
        Accessible.name: win.names[index]
        Accessible.selected: chosen
        onClicked: win.side = index
        background: Rectangle {
            radius: 9
            color: tab.chosen ? Qt.alpha(win.selectedColor, 0.11) : tab.hovered ? win.fieldColor : win.panel
            border.color: tab.visualFocus ? win.ink : tab.chosen ? win.selectedColor : win.line
            border.width: tab.visualFocus ? 2 : 1
        }
        contentItem: Column {
            spacing: 6
            topPadding: 10
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: 24
                height: 17
                radius: 4
                color: "transparent"
                border.color: tab.chosen ? win.selectedColor : win.dim
                Rectangle {
                    width: tab.index < 2 ? 4 : 16
                    height: tab.index < 2 ? 11 : 4
                    radius: 1.5
                    x: tab.index === 0 ? 17 : tab.index === 1 ? 3 : 4
                    y: tab.index === 2 ? 10 : 3
                    color: parent.border.color
                }
            }
            Txt {
                anchors.horizontalCenter: parent.horizontalCenter
                font.pixelSize: 12
                text: tab.text
                color: tab.chosen ? win.selectedColor : win.ink
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        enabled: !win.saving
        spacing: 0
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: win.gutter
            Layout.rightMargin: win.gutter
            Layout.preferredHeight: win.compact ? 66 : 78
            spacing: 12
            Rectangle {
                width: 34
                height: 28
                radius: 8
                color: win.accent
                Rectangle {
                    x: 5
                    y: 5
                    width: 24
                    height: 18
                    radius: 4
                    color: win.color
                    Rectangle {
                        x: 17
                        y: 3
                        width: 4
                        height: 12
                        radius: 2
                        color: win.accent
                    }
                }
            }
            Txt {
                text: "PadRim"
                font.pixelSize: 23
                font.weight: Font.Bold
                font.letterSpacing: -0.6
            }
            Rectangle {
                width: 1
                height: 24
                color: win.line
                Layout.leftMargin: 5
                Layout.rightMargin: 5
            }
            Choice {
                id: deviceChoice
                Layout.fillWidth: true
                Layout.maximumWidth: 350
                Layout.minimumWidth: 130
                model: win.devices
                textRole: "name"
                currentIndex: win.deviceIndex
                Accessible.name: "Тачпад"
                displayText: currentIndex < 0 ? (win.devices.length ? "Выберите тачпад" : "Нет тачпада") : currentText
                enabled: win.devices.length > 0
                onActivated: i => {
                    win.deviceIndex = i;
                    win.control = false;
                    win.dirty = true;
                    win.restart();
                }
            }
            AbstractButton {
                id: refresh
                implicitWidth: win.errorText ? 107 : 36
                implicitHeight: 38
                Accessible.name: "Обновить список устройств"
                ToolTip.text: "Обновить"
                ToolTip.visible: hovered
                background: Rectangle {
                    radius: 8
                    color: refresh.hovered ? win.fieldColor : "transparent"
                    border.color: refresh.visualFocus ? win.accent : "transparent"
                }
                Row {
                    anchors.centerIn: parent
                    spacing: 6
                    Glyph {
                        symbol: "refresh"
                        tint: win.dim
                    }
                    Txt {
                        text: "Обновить"
                        visible: !!win.errorText
                        height: 20
                    }
                }
                onClicked: win.scan()
            }
            Item {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
            }
            Rectangle {
                implicitWidth: modeRow.width + 8
                implicitHeight: 44
                color: win.panel
                radius: 11
                border.color: win.line
                Row {
                    id: modeRow
                    anchors.centerIn: parent
                    spacing: 3
                    Repeater {
                        model: ["Диагностика", "Управление"]
                        AbstractButton {
                            id: modeBtn
                            required property int index
                            required property string modelData
                            property bool chosen: win.control === (index === 1)
                            text: modelData
                            enabled: index === 0 || win.deviceIndex >= 0
                            opacity: enabled ? 1 : 0.5
                            Accessible.selected: chosen
                            implicitWidth: win.compact ? 128 : 144
                            implicitHeight: 36
                            background: Rectangle {
                                radius: 8
                                color: modeBtn.chosen ? Qt.alpha(win.accent, 0.15) : modeBtn.hovered ? win.fieldColor : "transparent"
                                border.color: modeBtn.visualFocus ? win.accent : "transparent"
                            }
                            Row {
                                anchors.centerIn: parent
                                spacing: 7
                                Glyph {
                                    symbol: modeBtn.index ? "play" : "pulse"
                                    tint: modeBtn.chosen ? win.accent : win.dim
                                }
                                Txt {
                                    text: modeBtn.text
                                    color: modeBtn.chosen ? win.accent : win.dim
                                    font.weight: Font.Medium
                                    height: 20
                                }
                            }
                            onClicked: {
                                win.control = index === 1;
                                debounce.stop();
                                win.restart();
                            }
                        }
                    }
                }
            }
        }
        Divider {}
        TextEdit {
            visible: !!text
            text: win.errorText
            Layout.fillWidth: true
            Layout.margins: 12
            Layout.maximumHeight: 74
            clip: true
            readOnly: true
            selectByMouse: true
            wrapMode: TextEdit.Wrap
            color: win.hues[1]
            font.pixelSize: 14
        }
        RowLayout {
            Layout.fillHeight: true
            Layout.fillWidth: true
            spacing: 0
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: win.gutter
                spacing: win.compact ? 12 : 20
                RowLayout {
                    Heading {
                        text: "Тачпад"
                        Layout.fillWidth: true
                    }
                    Rectangle {
                        width: 7
                        height: 7
                        radius: 4
                        color: win.online ? win.accent : win.hues[1]
                    }
                    Txt {
                        text: win.online ? "Подключён" : win.connecting ? "Подключение…" : "Нет связи"
                        font.pixelSize: 13
                        color: win.dim
                        Layout.leftMargin: 3
                    }
                }
                Item {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: 140
                    Rectangle {
                        id: pad
                        width: Math.min(parent.width, parent.height * 1.69)
                        height: width / 1.69
                        anchors.centerIn: parent
                        radius: 20
                        color: win.panel
                        border.color: Qt.alpha(win.ink, 0.3)
                        Canvas {
                            id: dots
                            anchors.fill: parent
                            anchors.margins: 14
                            onPaint: {
                                let ctx = getContext("2d");
                                ctx.reset();
                                ctx.fillStyle = Qt.alpha(win.ink, 0.15);
                                for (let x = width / 2 % 18; x < width; x += 18)
                                    for (let y = height / 2 % 18; y < height; y += 18)
                                        ctx.fillRect(x, y, 1.5, 1.5);
                            }
                            Connections {
                                target: win
                                function onInkChanged() {
                                    dots.requestPaint();
                                }
                            }
                        }
                        Item {
                            anchors.centerIn: parent
                            width: 16
                            height: 16
                            Rectangle {
                                anchors.centerIn: parent
                                width: 15
                                height: 1
                                color: win.line
                            }
                            Rectangle {
                                anchors.centerIn: parent
                                height: 15
                                width: 1
                                color: win.line
                            }
                        }
                        Repeater {
                            model: 4
                            delegate: Rectangle {
                                id: strip
                                required property int index
                                property bool vertical: index < 2
                                property var settings: win.config.zones[win.sides[index]]
                                property bool selected: win.side === index
                                property bool active: win.reading.edge === win.sides[index]
                                property int actionIndex: win.actions.indexOf(settings.action)
                                property color hue: actionIndex === 0 && !selected ? win.dim : win.hues[index]
                                width: vertical ? (pad.width - 12) * settings.width / 100 : pad.width - 12
                                height: vertical ? pad.height - 12 : (pad.height - 12) * settings.width / 100
                                x: index === 0 ? pad.width - width - 6 : 6
                                y: index === 2 ? pad.height - height - 6 : 6
                                radius: Math.min(14, width / 2, height / 2)
                                color: Qt.alpha(hue, active ? 0.36 : selected ? 0.20 : hit.containsMouse ? 0.16 : actionIndex === 0 ? 0.035 : 0.09)
                                border.color: Qt.alpha(hue, selected || active ? 0.95 : hit.containsMouse ? 0.7 : 0.26)
                                z: selected ? 2 : 1
                                Glyph {
                                    anchors.centerIn: parent
                                    symbol: win.icons[strip.actionIndex]
                                    tint: strip.hue
                                    scale: Math.min(1, (strip.vertical ? strip.width : strip.height) / 24)
                                }
                                MouseArea {
                                    id: hit
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: win.side = strip.index
                                    ToolTip.visible: containsMouse
                                    ToolTip.delay: 300
                                    ToolTip.text: win.names[strip.index] + " · " + win.titles[strip.actionIndex]
                                }
                            }
                        }
                        Canvas {
                            id: trace
                            anchors.fill: parent
                            z: 3
                            onPaint: {
                                let ctx = getContext("2d"), now = Date.now(), last = {};
                                ctx.reset();
                                for (let p of win.trails) {
                                    let prev = last[p.key];
                                    if (prev) {
                                        ctx.strokeStyle = Qt.alpha(win.ink, Math.max(0, 1 - (now - p.t) / 800));
                                        ctx.lineWidth = 3;
                                        ctx.lineCap = "round";
                                        ctx.beginPath();
                                        ctx.moveTo(prev.x * width / 100, prev.y * height / 100);
                                        ctx.lineTo(p.x * width / 100, p.y * height / 100);
                                        ctx.stroke();
                                    }
                                    last[p.key] = p;
                                }
                                for (let p of win.reading.points) {
                                    let x = p.x * width / 100, y = p.y * height / 100;
                                    ctx.fillStyle = win.ink;
                                    ctx.beginPath();
                                    ctx.arc(x, y, 8, 0, 2 * Math.PI);
                                    ctx.fill();
                                    ctx.strokeStyle = win.ink;
                                    ctx.lineWidth = 1.5;
                                    ctx.beginPath();
                                    ctx.arc(x, y, 13, 0, 2 * Math.PI);
                                    ctx.stroke();
                                }
                            }
                            Timer {
                                id: fade
                                interval: 17
                                repeat: true
                                onTriggered: {
                                    let cutoff = Date.now() - 800;
                                    while (win.trails.length && win.trails[0].t < cutoff)
                                        win.trails.shift();
                                    trace.requestPaint();
                                    if (!win.trails.length)
                                        fade.stop();
                                }
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12
                    Txt {
                        text: win.reading.status
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        font.weight: Font.Medium
                    }
                    Txt {
                        text: win.reading.result
                        color: win.hues[Math.max(0, win.sides.indexOf(win.reading.edge))]
                        font.weight: Font.DemiBold
                    }
                }
                Divider {}
                GridLayout {
                    columns: 3
                    rowSpacing: 7
                    columnSpacing: 12
                    Layout.fillWidth: true
                    Repeater {
                        model: ["Пальцев   " + win.reading.points.length, "Координата X", "Координата Y"]
                        Txt {
                            required property string modelData
                            Layout.fillWidth: true
                            Layout.preferredWidth: 100
                            text: modelData
                            color: win.dim
                            font.pixelSize: 13
                        }
                    }
                    ListView {
                        Layout.columnSpan: 3
                        Layout.fillWidth: true
                        Layout.preferredHeight: win.compact ? 45 : 54
                        clip: true
                        model: Math.max(1, win.reading.points.length)
                        delegate: RowLayout {
                            id: contactRow
                            required property int index
                            width: ListView.view.width
                            height: win.compact ? 22 : 26
                            spacing: 12
                            property var point: win.reading.points[index]
                            Repeater {
                                model: ["", "x", "y"]
                                Txt {
                                    required property var modelData
                                    required property int index
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 100
                                    elide: Text.ElideRight
                                    font.family: "Adwaita Mono"
                                    font.pixelSize: win.compact ? 12 : 14
                                    text: !contactRow.point ? "—" : !index ? "Палец " + (contactRow.index + 1) :
                                        contactRow.point[modelData].toFixed(1) + "% (" + contactRow.point[index === 1 ? "rawX" : "rawY"] + ")"
                                }
                            }
                        }
                        ScrollBar.vertical: ScrollBar {}
                    }
                }
            }
            Rectangle {
                width: 1
                Layout.fillHeight: true
                color: win.line
            }
            Rectangle {
                Layout.preferredWidth: win.compact ? 326 : 374
                Layout.fillHeight: true
                color: Qt.alpha(win.ink, 0.025)
                ScrollView {
                    id: scroll
                    anchors.fill: parent
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    ColumnLayout {
                        id: settingsColumn
                        width: scroll.availableWidth - 2 * win.gutter
                        x: win.gutter
                        spacing: win.compact ? 10 : 15
                        Item {
                            height: win.gutter - parent.spacing
                        }
                        Heading {
                            text: "Настройки зоны"
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            Repeater {
                                id: tabs
                                model: 4
                                EdgeTab {}
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 7
                            Txt {
                                text: "Действие"
                                color: win.dim
                                font.pixelSize: 13
                            }
                            Choice {
                                Layout.fillWidth: true
                                model: win.titles
                                currentIndex: win.actions.indexOf(win.zone.action)
                                symbol: win.icons[currentIndex] || ""
                                Accessible.name: "Действие"
                                onActivated: i => win.edit("action", win.actions[i])
                            }
                        }
                        Divider {}
                        Tune {
                            caption: "Ширина зоны"
                            field: "width"
                            low: 2
                            high: 35
                        }
                        Tune {
                            caption: "Порог движения"
                            field: "threshold"
                            high: 30
                        }
                        Tune {
                            caption: "Время распознавания"
                            field: "timeout"
                            suffix: " мс"
                            low: 50
                            high: 1000
                            increment: 10
                        }
                        Divider {
                            visible: win.analog || win.zone.action === "tracks"
                        }
                        Toggle {
                            visible: win.analog
                            text: "Пошаговый режим"
                            checked: win.zone.stepped
                            onClicked: win.edit("stepped", checked)
                        }
                        Tune {
                            visible: win.analog && win.zone.stepped
                            caption: "Шаг"
                            field: "step"
                            high: 30
                        }
                        Toggle {
                            visible: win.analog || win.zone.action === "tracks"
                            text: "Инверсия направления"
                            checked: win.zone.invert
                            onClicked: win.edit("invert", checked)
                        }
                        Item {
                            height: 8
                        }
                    }
                }
            }
        }
        Divider {}
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: win.gutter
            Layout.rightMargin: win.gutter
            Layout.preferredHeight: win.compact ? 64 : 76
            spacing: 10
            Toggle {
                text: "Подавлять курсор"
                endAligned: false
                checked: win.config.exclusive
                onClicked: {
                    win.config = Object.assign({}, win.config, {
                        exclusive: checked
                    });
                    win.changedSettings();
                }
                ToolTip.visible: hovered
                ToolTip.text: "Экспериментальная функция · только в режиме управления"
            }
            Toggle {
                Layout.leftMargin: win.compact ? 4 : 15
                text: "Автозапуск"
                endAligned: false
                checked: win.autoStart
                onClicked: {
                    win.autoStart = checked;
                    win.dirty = true;
                    win.notice = checked ? "При входе без окна" : "Запуск вручную";
                }
                ToolTip.visible: hovered || visualFocus
                ToolTip.text: "После «Применить» жесты работают при входе и после закрытия окна.\nДля правила доступа к тачпаду потребуется подтверждение администратора."
            }
            Txt {
                Layout.fillWidth: true
                text: win.notice || (win.dirty ? "Есть изменения" : "")
                color: win.dim
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignHCenter
                ToolTip.visible: truncated && noteHover.hovered
                ToolTip.text: text
                HoverHandler {
                    id: noteHover
                }
            }
            Cmd {
                text: "Сбросить"
                onClicked: {
                    win.config = win.backend.initial();
                    win.changedSettings();
                }
            }
            Cmd {
                text: "Применить"
                primary: true
                onClicked: win.apply()
            }
        }
    }
}
