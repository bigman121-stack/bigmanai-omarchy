import QtQuick
import QtQuick.Layouts
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "bigmanai.monitor"

  readonly property string pluginDir: {
    var dir = String(Qt.resolvedUrl("."))
    if (dir.indexOf("file://") === 0) dir = dir.substring(7)
    return dir.replace(/\/$/, "")
  }
  readonly property string probePath: pluginDir + "/status_probe.py"

  readonly property bool monitoring: boolSetting("monitoringEnabled", true)
  readonly property int refreshSec: intSetting("refreshIntervalSec", 60, 30, 300)
  readonly property string githubRepo: repoSetting("githubRepo", "bigman121-stack/bigmanai")
  readonly property real weatherLat: numSetting("weatherLatitude", -37.8136, -90, 90)
  readonly property real weatherLon: numSetting("weatherLongitude", 144.9631, -180, 180)

  property bool popupOpen: false

  property string serverState: "checking"
  property int httpStatus: 0
  property string localService: "unknown"
  property string tunnelService: "unknown"
  property string localServer: "stopped"
  property string previewState: "stopped"
  property string servingFrom: "offline"
  property int uptimeSeconds: -1

  property string weatherState: "checking"
  property real tempC: 0
  property real windKmh: 0
  property int weatherCode: -1

  property string githubState: "checking"
  property string githubIndicator: "unknown"
  property string repoState: "unavailable"
  property string repoPushedAt: ""

  property string logsState: "checking"
  property int logErrors: 0
  property int logWarnings: 0
  property int logWindowMinutes: 15
  property string lastLogEntry: ""

  property string lastChecked: ""

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  function boolSetting(name, fallback) {
    var value = setting(name, fallback)
    if (typeof value === "boolean") return value
    var text = String(value).trim().toLowerCase()
    if (["true", "1", "yes", "on"].indexOf(text) !== -1) return true
    if (["false", "0", "no", "off"].indexOf(text) !== -1) return false
    return fallback
  }

  function intSetting(name, fallback, min, max) {
    var value = parseInt(String(setting(name, fallback)), 10)
    if (!isFinite(value)) value = fallback
    return Math.max(min, Math.min(max, value))
  }

  function numSetting(name, fallback, min, max) {
    var value = Number(setting(name, fallback))
    if (!isFinite(value)) value = fallback
    return Math.max(min, Math.min(max, value))
  }

  function repoSetting(name, fallback) {
    var text = String(setting(name, fallback)).trim()
    if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(text) || text.indexOf("..") !== -1)
      return fallback
    return text
  }

  function close() { popupOpen = false }

  function fmtNum(value, decimals) {
    return Commons.I18n.formatNumber(value, decimals === undefined ? 0 : decimals)
  }

  function formatUptime(seconds) {
    if (seconds < 0) return strings.t("uptime.unknown")
    var totalMin = Math.floor(seconds / 60)
    var days = Math.floor(totalMin / 1440)
    var hours = Math.floor((totalMin % 1440) / 60)
    var mins = totalMin % 60
    if (days > 0) return fmtNum(days) + "d " + fmtNum(hours) + "h"
    if (hours > 0) return fmtNum(hours) + "h " + fmtNum(mins) + "m"
    return fmtNum(Math.max(1, mins)) + "m"
  }

  function weatherKind(code) {
    if (code === 0) return "clear"
    if (code === 1 || code === 2) return "partly"
    if (code === 3) return "cloudy"
    if (code === 45 || code === 48) return "fog"
    if (code >= 51 && code <= 57) return "drizzle"
    if ((code >= 61 && code <= 67) || (code >= 80 && code <= 82)) return "rain"
    if ((code >= 71 && code <= 77) || code === 85 || code === 86) return "snow"
    if (code >= 95 && code <= 99) return "storm"
    return "unknown"
  }

  function weatherGlyph(code) {
    var kind = weatherKind(code)
    if (kind === "clear") return "󰖙"
    if (kind === "partly") return "󰖕"
    if (kind === "cloudy") return "󰖐"
    if (kind === "fog") return "󰖑"
    if (kind === "drizzle") return "󰖗"
    if (kind === "rain") return "󰖗"
    if (kind === "snow") return "󰖘"
    if (kind === "storm") return "󰖓"
    return "󰖐"
  }

  function stateColor(state) {
    if (state === "online" || state === "operational" || state === "ok")
      return Commons.Color.accent
    if (state === "degraded" || state === "warning" || state === "stopped")
      return Commons.Color.warning
    if (state === "offline" || state === "outage" || state === "errors" || state === "error")
      return Commons.Color.urgent
    return Commons.Color.muted
  }

  function serverStatusText() {
    if (serverState === "checking") return strings.t("status.checking")
    if (serverState === "disabled") return strings.t("status.disabled")
    return strings.t("status." + serverState)
  }

  function serverDetailText() {
    if (serverState === "online") return strings.t("detail.online")
    if (serverState === "degraded") return strings.t("detail.degraded")
    if (serverState === "offline") return strings.t("detail.offline")
    return serverStatusText()
  }

  function weatherSummaryShort() {
    if (weatherState !== "ok") return strings.t("weather.error")
    return fmtNum(tempC, 1) + "°C " + strings.t("weather.label." + weatherKind(weatherCode))
  }

  function githubStatusText() {
    if (githubState === "operational") return strings.t("github.operational")
    if (githubState === "degraded") return strings.t("github.degraded")
    if (githubState === "outage") return strings.t("github.outage")
    if (githubState === "checking") return strings.t("status.checking")
    if (githubState === "disabled") return strings.t("status.disabled")
    return strings.t("github.error")
  }

  function logsStatusText() {
    if (logsState === "ok") return strings.t("logs.ok")
    if (logsState === "warning") return strings.t("logs.warning").arg(fmtNum(logWarnings))
    if (logsState === "errors") return strings.t("logs.errors").arg(fmtNum(logErrors))
    if (logsState === "stopped") return strings.t("logs.stopped")
    if (logsState === "checking") return strings.t("status.checking")
    if (logsState === "disabled") return strings.t("status.disabled")
    return strings.t("logs.unavailable")
  }

  function needsAttention() {
    if (!monitoring && serverState === "disabled") return false
    return serverState === "offline" || serverState === "degraded"
      || logsState === "errors" || githubState === "outage"
  }

  function tooltipSummary() {
    if (!monitoring && serverState === "disabled") return strings.t("status.disabled")
    var gh = githubState === "operational" ? strings.t("github.operational") : githubStatusText()
    return strings.t("tooltip")
      .arg(serverStatusText())
      .arg(weatherSummaryShort())
      .arg(gh)
      .arg(logsStatusText())
  }

  function openUrl(url) {
    close()
    Util.execArgv(["omarchy-launch-browser", url])
  }

  function openHub() {
    openUrl("https://bigmanai.com/hub.html")
  }

  function openPreviewHub() {
    openUrl("http://localhost:8898/hub.html")
  }

  function openLocalHub() {
    openUrl("http://localhost:8899/hub.html")
  }

  function openGithub() {
    openUrl("https://github.com/" + githubRepo)
  }

  function openLogsTerminal() {
    close()
    Util.execArgv(["omarchy-launch-terminal", "journalctl", "--user", "-u", "bigmanai.service", "-n", "150", "-f"])
  }

  function markChecking() {
    serverState = "checking"
    weatherState = "checking"
    githubState = "checking"
    logsState = "checking"
  }

  function resetDisabled() {
    serverState = "disabled"
    weatherState = "disabled"
    githubState = "disabled"
    logsState = "disabled"
    httpStatus = 0
    uptimeSeconds = -1
    previewState = "stopped"
    localServer = "stopped"
    servingFrom = "offline"
    lastChecked = ""
  }

  function refresh(manual) {
    if (probe.running) return
    if (!monitoring && !manual) return
    markChecking()
    probe.running = true
  }

  function pickEnum(value, allowed, fallback) {
    return allowed.indexOf(value) !== -1 ? value : fallback
  }

  function pickInt(value, low, high, fallback) {
    var n = Number(value)
    if (!isFinite(n)) return fallback
    return Math.max(low, Math.min(high, Math.round(n)))
  }

  function pickReal(value, low, high, fallback) {
    var n = Number(value)
    if (!isFinite(n)) return fallback
    return Math.max(low, Math.min(high, n))
  }

  function shortText(value, maxLen) {
    if (typeof value !== "string") return ""
    return value.length > maxLen ? value.substring(0, maxLen) : value
  }

  function applyProbe(raw) {
    var data
    try {
      data = JSON.parse(String(raw || ""))
    } catch (e) {
      data = null
    }
    if (!data || !data.server || !data.weather || !data.github || !data.logs) {
      serverState = "offline"
      weatherState = "error"
      githubState = "error"
      logsState = "unavailable"
      return
    }

    var s = data.server
    serverState = pickEnum(s.state, ["online", "degraded", "offline"], "offline")
    httpStatus = pickInt(s.httpStatus, 0, 599, 0)
    localService = shortText(pickEnum(s.localService, ["active", "inactive", "failed", "activating", "deactivating", "unknown"], "unknown"), 16)
    tunnelService = shortText(pickEnum(s.tunnelService, ["active", "inactive", "failed", "activating", "deactivating", "unknown"], "unknown"), 16)
    localServer = pickEnum(s.localServer, ["running", "stopped"], "stopped")
    previewState = pickEnum(s.preview, ["running", "stopped"], "stopped")
    servingFrom = pickEnum(s.servingFrom, ["this-pc", "remote", "offline"], "offline")
    uptimeSeconds = pickInt(s.uptimeSeconds, -1, 3153600000, -1)

    var w = data.weather
    weatherState = pickEnum(w.state, ["ok", "error"], "error")
    tempC = pickReal(w.tempC, -100, 70, 0)
    windKmh = pickReal(w.windKmh, 0, 600, 0)
    weatherCode = pickInt(w.code, -1, 99, -1)

    var g = data.github
    githubState = pickEnum(g.state, ["operational", "degraded", "outage", "error"], "error")
    githubIndicator = pickEnum(g.indicator, ["none", "minor", "major", "critical", "unknown"], "unknown")
    repoState = pickEnum(g.repoState, ["active", "archived", "disabled", "not-found", "unavailable"], "unavailable")
    repoPushedAt = shortText(g.repoPushedAt, 32)

    var l = data.logs
    logsState = pickEnum(l.state, ["ok", "warning", "errors", "stopped", "unavailable"], "unavailable")
    logErrors = pickInt(l.errors, 0, 100000, 0)
    logWarnings = pickInt(l.warnings, 0, 100000, 0)
    logWindowMinutes = pickInt(l.windowMinutes, 1, 1440, 15)
    lastLogEntry = shortText(l.lastEntry, 32)

    lastChecked = Qt.formatTime(new Date(), Qt.locale(Commons.I18n.formatLocale).timeFormat(Locale.ShortFormat))
  }

  onMonitoringChanged: {
    probeTimeout.stop()
    probe.running = false
    if (monitoring) refresh(false)
    else resetDisabled()
  }

  Component.onCompleted: {
    if (monitoring) Qt.callLater(function() { root.refresh(false) })
    else resetDisabled()
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "󰕮"
    labelText: ""
    slotSize: Style.bar.statusSlot
    active: root.needsAttention()
    tooltipText: root.tooltipSummary()
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) {
        if (root.previewState === "running") root.openPreviewHub()
        else root.openHub()
      } else if (mouseButton === Qt.MiddleButton) {
        root.refresh(true)
      } else {
        if (!root.popupOpen) root.refresh(true)
        root.popupOpen = !root.popupOpen
      }
    }
  }

  Timer {
    interval: root.refreshSec * 1000
    repeat: true
    running: root.monitoring && root.visible
    triggeredOnStart: true
    onTriggered: root.refresh(false)
  }

  Process {
    id: probe
    command: [
      "/usr/bin/python3",
      root.probePath,
      "--repo", root.githubRepo,
      "--lat", String(root.weatherLat),
      "--lon", String(root.weatherLon)
    ]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.applyProbe(text)
    }
    onExited: function(exitCode, exitStatus) {
      probeTimeout.stop()
      if (exitCode !== 0 && root.serverState === "checking") {
        serverState = "offline"
        weatherState = "error"
        githubState = "error"
        logsState = "unavailable"
      }
    }
  }

  Timer {
    id: probeTimeout
    interval: 16000
    repeat: false
    running: probe.running
    onTriggered: {
      probe.running = false
      if (root.serverState === "checking") root.applyProbe("")
    }
  }

  PopupCard {
    id: popup
    anchorItem: button
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(440))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    ColumnLayout {
      id: column
      width: parent.width
      spacing: Style.space(8)

      Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        text: strings.t("title")
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.subtitle
        font.bold: true
      }

      Text {
        Layout.fillWidth: true
        visible: root.lastChecked !== ""
        textFormat: Text.PlainText
        text: strings.t("lastChecked").arg(root.lastChecked)
        color: Commons.Color.muted
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }

      PanelSeparator { Layout.fillWidth: true; foreground: Commons.Color.popups.text }

      PanelSectionHeader {
        text: strings.t("section.server")
        foreground: Commons.Color.popups.text
      }

      RowLayout {
        Layout.fillWidth: true
        spacing: Style.space(8)
        Text {
          textFormat: Text.PlainText
          text: root.serverStatusText()
          color: root.stateColor(root.serverState)
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          font.bold: true
        }
        Text {
          Layout.fillWidth: true
          horizontalAlignment: Text.AlignRight
          visible: root.httpStatus > 0
          textFormat: Text.PlainText
          text: strings.t("httpStatus").arg(fmtNum(root.httpStatus))
          color: Commons.Color.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }
      }

      Text {
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: root.serverDetailText()
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.bodySmall
      }

      GridLayout {
        Layout.fillWidth: true
        columns: 2
        columnSpacing: Style.space(10)
        rowSpacing: Style.space(2)

        Text {
          textFormat: Text.PlainText
          text: strings.t("srv.host.label")
          color: Commons.Color.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: strings.t("servingShort." + root.servingFrom)
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }

        Text {
          textFormat: Text.PlainText
          text: strings.t("srv.local.label")
          color: Commons.Color.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: root.localService
          color: root.localService === "active" ? Commons.Color.popups.text : (root.localService === "failed" ? Commons.Color.urgent : Commons.Color.muted)
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }

        Text {
          textFormat: Text.PlainText
          text: strings.t("srv.tunnel.label")
          color: Commons.Color.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: root.tunnelService
          color: root.tunnelService === "active" ? Commons.Color.popups.text : (root.tunnelService === "failed" ? Commons.Color.urgent : Commons.Color.muted)
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }

        Text {
          textFormat: Text.PlainText
          text: strings.t("srv.uptime.label")
          color: Commons.Color.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: root.formatUptime(root.uptimeSeconds)
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }

        Text {
          textFormat: Text.PlainText
          text: strings.t("srv.preview.label")
          color: Commons.Color.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: root.previewState === "running" ? strings.t("state.running") : strings.t("state.stopped")
          color: root.previewState === "running" ? Commons.Color.popups.text : Commons.Color.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
      }

      PanelSeparator { Layout.fillWidth: true; foreground: Commons.Color.popups.text }

      PanelSectionHeader {
        text: strings.t("section.weather")
        foreground: Commons.Color.popups.text
      }

      RowLayout {
        Layout.fillWidth: true
        spacing: Style.space(8)
        Text {
          visible: root.weatherState === "ok"
          textFormat: Text.PlainText
          text: root.weatherGlyph(root.weatherCode)
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.iconLarge
        }
        Text {
          visible: root.weatherState === "ok"
          textFormat: Text.PlainText
          text: strings.t("weather.temp").arg(fmtNum(root.tempC, 1))
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.subtitle
          font.bold: true
        }
        Text {
          Layout.fillWidth: true
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: root.weatherState === "ok"
            ? strings.t("weather.condWind").arg(strings.t("weather.label." + root.weatherKind(root.weatherCode))).arg(fmtNum(root.windKmh, 1))
            : (root.weatherState === "checking" ? strings.t("status.checking") : strings.t("weather.error"))
          color: root.weatherState === "ok" ? Commons.Color.popups.text : Commons.Color.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
      }

      PanelSeparator { Layout.fillWidth: true; foreground: Commons.Color.popups.text }

      PanelSectionHeader {
        text: strings.t("section.github")
        foreground: Commons.Color.popups.text
      }

      RowLayout {
        Layout.fillWidth: true
        spacing: Style.space(8)
        Text {
          textFormat: Text.PlainText
          text: root.githubStatusText()
          color: root.stateColor(root.githubState)
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          font.bold: true
        }
        Text {
          Layout.fillWidth: true
          horizontalAlignment: Text.AlignRight
          elide: Text.ElideRight
          textFormat: Text.PlainText
          text: strings.t("github.platform").arg(strings.t("github.platform." + root.githubIndicator))
          color: Commons.Color.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }
      }

      Text {
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: strings.t("github.repo." + root.repoState)
          + (root.repoPushedAt !== "" ? " · " + strings.t("github.pushedAt").arg(root.repoPushedAt) : "")
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.bodySmall
      }

      PanelSeparator { Layout.fillWidth: true; foreground: Commons.Color.popups.text }

      PanelSectionHeader {
        text: strings.t("section.logs")
        foreground: Commons.Color.popups.text
      }

      Text {
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: root.logsStatusText()
        color: root.stateColor(root.logsState)
        font.family: Style.font.family
        font.pixelSize: Style.font.body
        font.bold: true
      }

      Text {
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        visible: root.logsState === "ok" || root.logsState === "warning" || root.logsState === "errors" || root.logsState === "stopped"
        textFormat: Text.PlainText
        text: strings.t("logs.counts")
          .arg(fmtNum(root.logErrors))
          .arg(fmtNum(root.logWarnings))
          .arg(fmtNum(root.logWindowMinutes))
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.bodySmall
      }

      Text {
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: strings.t("logs.last").arg(root.lastLogEntry !== "" ? root.lastLogEntry : strings.t("logs.last.none"))
        color: Commons.Color.muted
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }

      PanelSeparator { Layout.fillWidth: true; foreground: Commons.Color.popups.text }

      Button {
        Layout.fillWidth: true
        leftAlign: true
        foreground: Commons.Color.popups.text
        iconText: "󰑐"
        text: strings.t("refresh")
        enabled: !probe.running
        opacity: enabled ? 1 : 0.5
        onClicked: root.refresh(true)
      }

      Button {
        Layout.fillWidth: true
        leftAlign: true
        foreground: Commons.Color.popups.text
        iconText: "󰏌"
        text: strings.t("openHub")
        onClicked: root.openHub()
      }

      Button {
        Layout.fillWidth: true
        leftAlign: true
        visible: root.previewState === "running"
        foreground: Commons.Color.popups.text
        iconText: "󰏌"
        text: strings.t("openPreviewHub")
        onClicked: root.openPreviewHub()
      }

      Button {
        Layout.fillWidth: true
        leftAlign: true
        visible: root.localServer === "running"
        foreground: Commons.Color.popups.text
        iconText: "󰏌"
        text: strings.t("openLocalHub")
        onClicked: root.openLocalHub()
      }

      Button {
        Layout.fillWidth: true
        leftAlign: true
        foreground: Commons.Color.popups.text
        iconText: "󰊤"
        text: strings.t("openGithub")
        onClicked: root.openGithub()
      }

      Button {
        Layout.fillWidth: true
        leftAlign: true
        foreground: Commons.Color.popups.text
        iconText: "󰧭"
        text: strings.t("openLogs")
        onClicked: root.openLogsTerminal()
      }
    }
  }
}
