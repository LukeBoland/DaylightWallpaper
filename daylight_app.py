#!/usr/bin/env python3
import json
import os
import sys
import xml.etree.ElementTree as ET
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QByteArray, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStatusBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


IMAGE_SOURCES = [
    ("wikimedia", "Wikimedia Commons — Featured Picture"),
    ("nasa", "NASA — Astronomy Picture"),
    ("bing", "Bing — Image of the Day"),
    ("flickr", "Flickr — Public Photos"),
    ("xkcd", "xkcd — Comic of the Day"),
    ("picsum", "Picsum — Daily Photo"),
]
NEWS_TOPICS = [
    ("world", "World news"),
    ("technology", "Technology news"),
    ("australia", "Australian news"),
    ("business", "Business news"),
    ("science", "Science news"),
    ("sports", "Sports news"),
    ("entertainment", "Entertainment news"),
    ("health", "Health news"),
    ("gaming", "Gaming news"),
    ("humble_bundle", "New Humble Bundles"),
    ("free_games", "Free PC games"),
]
NEWS_LANGUAGES = [
    "English", "Spanish", "French", "German", "Italian", "Portuguese",
    "Japanese", "Chinese", "Arabic", "Russian", "Hindi", "Dutch",
]
ATOM_NAMESPACE = "{http://www.w3.org/2005/Atom}"


def configured_port():
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    config_path = config_home / "daylight-wallpaper" / "server.json"
    try:
        value = json.loads(config_path.read_text(encoding="utf-8")).get("port", 8080)
    except (OSError, json.JSONDecodeError, AttributeError):
        return 8080
    if isinstance(value, int) and not isinstance(value, bool) and 1024 <= value <= 65535:
        return value
    return 8080


class DaylightWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Daylight Settings")
        self.resize(900, 720)
        self.port = configured_port()
        self.manager = QNetworkAccessManager(self)
        self.settings_loaded = False

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self.setStatusBar(QStatusBar())
        self._build_settings_tab()
        self._build_feeds_tab()
        self._load_settings()

    def _api_url(self, path, port=None):
        return QUrl(f"http://127.0.0.1:{port or self.port}{path}")

    def _request(self, method, path, payload, callback, port=None):
        request = QNetworkRequest(self._api_url(path, port))
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        if hasattr(request, "setTransferTimeout"):
            request.setTransferTimeout(15000)
        encoded = QByteArray(json.dumps(payload).encode("utf-8")) if payload is not None else QByteArray()
        reply = getattr(self.manager, method)(request, encoded) if payload is not None else self.manager.get(request)
        reply.finished.connect(lambda: self._finish_request(reply, callback))

    def _finish_request(self, reply, callback):
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        body = bytes(reply.readAll())
        error = reply.errorString() if reply.error() else ""
        reply.deleteLater()
        callback(status, body, error)

    def _set_status(self, message, error=False):
        self.statusBar().showMessage(message, 8000)
        if error:
            QMessageBox.warning(self, "Daylight", message)

    def _build_settings_tab(self):
        page = QWidget()
        page_layout = QVBoxLayout(page)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        layout = QVBoxLayout(content)

        self.image_checks = self._add_check_group(
            layout, "Image sources", IMAGE_SOURCES, columns=2
        )
        self.topic_checks = self._add_check_group(
            layout, "News feeds", NEWS_TOPICS, columns=3
        )
        subscriptions = QGroupBox("RSS and Atom subscriptions")
        subscriptions_layout = QVBoxLayout(subscriptions)
        subscriptions_layout.addWidget(QLabel(
            "Subscribe to all selected topics or an individual feed. "
            "Feeds update automatically about every 15 minutes while Daylight is running."
        ))
        self.feed_subscription_links = QLabel()
        self.feed_subscription_links.setWordWrap(True)
        self.feed_subscription_links.setOpenExternalLinks(True)
        self.feed_subscription_links.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction
        )
        subscriptions_layout.addWidget(self.feed_subscription_links)
        layout.addWidget(subscriptions)
        for check in self.topic_checks.values():
            check.toggled.connect(self._update_feed_subscription_links)
        self._update_feed_subscription_links()

        self.language_checks = self._add_check_group(
            layout,
            "Headline languages",
            [(language, language) for language in NEWS_LANGUAGES],
            columns=4,
        )

        server_group = QGroupBox("Local server")
        server_form = QFormLayout(server_group)
        self.port_input = QSpinBox()
        self.port_input.setRange(1024, 65535)
        server_form.addRow("TCP port", self.port_input)
        layout.addWidget(server_group)

        weather_group = QGroupBox("Local weather")
        weather_form = QFormLayout(weather_group)
        self.weather_enabled = QCheckBox("Show local weather")
        self.location_label = QLineEdit()
        self.location_label.setMaxLength(80)
        self.location_label.setPlaceholderText("Optional, e.g. Melbourne")
        self.latitude = QLineEdit()
        self.latitude.setPlaceholderText("Optional, −90 to 90")
        self.longitude = QLineEdit()
        self.longitude.setPlaceholderText("Optional, −180 to 180")
        weather_form.addRow(self.weather_enabled)
        weather_form.addRow("Location name", self.location_label)
        weather_form.addRow("Latitude", self.latitude)
        weather_form.addRow("Longitude", self.longitude)
        layout.addWidget(weather_group)

        button_row = QHBoxLayout()
        button_row.addStretch()
        self.reload_button = QPushButton("Reload settings")
        self.save_button = QPushButton("Save settings")
        self.save_button.setDefault(True)
        self.reload_button.clicked.connect(self._load_settings)
        self.save_button.clicked.connect(self._save_settings)
        button_row.addWidget(self.reload_button)
        button_row.addWidget(self.save_button)
        layout.addLayout(button_row)
        layout.addStretch()
        scroll.setWidget(content)
        page_layout.addWidget(scroll)
        self.tabs.addTab(page, "Settings")

    def _update_feed_subscription_links(self):
        selected_topics = [
            (key, label)
            for key, label in NEWS_TOPICS
            if self.topic_checks[key].isChecked()
        ]
        if not selected_topics:
            self.feed_subscription_links.setText(
                "Select at least one news feed to show subscription links."
            )
            return

        def link(path, label):
            return f'<a href="{self._api_url(path).toString()}">{label}</a>'

        all_feeds = (
            f"All selected topics: {link('/feeds/rss.xml', 'RSS')} · "
            f"{link('/feeds/atom.xml', 'Atom')}"
        )
        topic_feeds = "<br>".join(
            f"{escape(label)}: {link(f'/feeds/{key}.rss', 'RSS')} · "
            f"{link(f'/feeds/{key}.atom', 'Atom')}"
            for key, label in selected_topics
        )
        self.feed_subscription_links.setText(f"{all_feeds}<br>{topic_feeds}")

    def _add_check_group(self, parent_layout, title, choices, columns):
        group = QGroupBox(title)
        grid = QGridLayout(group)
        checks = {}
        for index, (key, label) in enumerate(choices):
            check = QCheckBox(label)
            checks[key] = check
            grid.addWidget(check, index // columns, index % columns)
        parent_layout.addWidget(group)
        return checks

    def _build_feeds_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Feed"))
        self.feed_selector = QComboBox()
        self.feed_selector.addItem("All selected feeds", "/feeds/rss.xml")
        for topic, label in NEWS_TOPICS:
            self.feed_selector.addItem(label, f"/feeds/{topic}.rss")
        controls.addWidget(self.feed_selector, 1)
        self.refresh_feeds_button = QPushButton("Refresh")
        controls.addWidget(self.refresh_feeds_button)
        layout.addLayout(controls)

        self.feed_updated = QLabel("Headlines from Daylight's local RSS feed")
        self.feed_updated.setWordWrap(True)
        layout.addWidget(self.feed_updated)
        self.feed_table = QTableWidget(0, 3)
        self.feed_table.setHorizontalHeaderLabels(["Headline", "Topic", "Published"])
        self.feed_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.feed_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.feed_table.setAlternatingRowColors(True)
        self.feed_table.horizontalHeader().setStretchLastSection(True)
        self.feed_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.feed_table.cellDoubleClicked.connect(self._open_selected_headline)
        layout.addWidget(self.feed_table, 1)
        self.feed_selector.currentIndexChanged.connect(self._load_feed)
        self.refresh_feeds_button.clicked.connect(self._load_feed)
        self.tabs.addTab(page, "RSS headlines")

    def _load_settings(self):
        self.reload_button.setEnabled(False)
        self._set_status("Loading Daylight settings…")

        def loaded(status, body, error):
            self.reload_button.setEnabled(True)
            if status != 200:
                self._set_status(
                    f"Could not load Daylight settings: {self._response_error(body, status) if status else error}",
                    error=True,
                )
                return
            try:
                settings = json.loads(body)
                self._populate_settings(settings)
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exception:
                self._set_status(f"Invalid settings response: {exception}", error=True)
                return
            self.settings_loaded = True
            self._set_status("Settings loaded.")
            self._load_feed()

        self._request("get", "/api/settings", None, loaded)

    def _populate_settings(self, settings):
        for key, check in self.image_checks.items():
            check.setChecked(key in settings["imageSources"])
        for key, check in self.topic_checks.items():
            check.setChecked(key in settings["newsTopics"])
        for key, check in self.language_checks.items():
            check.setChecked(key in settings["newsLanguages"])
        weather = settings["weather"]
        self.weather_enabled.setChecked(weather["enabled"])
        self.location_label.setText(weather.get("label", ""))
        if weather.get("latitude") is not None:
            self.latitude.setText(str(weather["latitude"]))
        else:
            self.latitude.clear()
        if weather.get("longitude") is not None:
            self.longitude.setText(str(weather["longitude"]))
        else:
            self.longitude.clear()
        self.port = int(settings.get("port", self.port))
        self.port_input.setValue(self.port)
        self._update_feed_subscription_links()
        current_path = self.feed_selector.currentData()
        self.feed_selector.blockSignals(True)
        self.feed_selector.clear()
        self.feed_selector.addItem("All selected feeds", "/feeds/rss.xml")
        for key, label in NEWS_TOPICS:
            if key in settings["newsTopics"]:
                self.feed_selector.addItem(label, f"/feeds/{key}.rss")
        selected_index = self.feed_selector.findData(current_path)
        self.feed_selector.setCurrentIndex(max(0, selected_index))
        self.feed_selector.blockSignals(False)

    def _settings_payload(self):
        image_sources = [key for key, check in self.image_checks.items() if check.isChecked()]
        topics = [key for key, check in self.topic_checks.items() if check.isChecked()]
        languages = [key for key, check in self.language_checks.items() if check.isChecked()]
        if not image_sources or not topics or not languages:
            raise ValueError("Select at least one image source, news feed, and language.")
        latitude_text = self.latitude.text().strip()
        longitude_text = self.longitude.text().strip()
        if bool(latitude_text) != bool(longitude_text):
            raise ValueError("Enter both latitude and longitude, or leave both blank.")
        if self.weather_enabled.isChecked() and not latitude_text:
            raise ValueError("Enter coordinates before enabling local weather.")
        try:
            latitude = float(latitude_text) if latitude_text else None
            longitude = float(longitude_text) if longitude_text else None
        except ValueError as error:
            raise ValueError("Latitude and longitude must be valid numbers.") from error
        if latitude is not None and not -90 <= latitude <= 90:
            raise ValueError("Latitude must be between −90 and 90.")
        if longitude is not None and not -180 <= longitude <= 180:
            raise ValueError("Longitude must be between −180 and 180.")
        weather = {
            "enabled": self.weather_enabled.isChecked(),
            "label": self.location_label.text().strip(),
            "latitude": latitude,
            "longitude": longitude,
        }
        return {
            "imageSources": image_sources,
            "newsTopics": topics,
            "newsLanguages": languages,
            "weather": weather,
        }

    def _save_settings(self):
        if not self.settings_loaded:
            self._set_status("Load settings from the Daylight service before saving.", error=True)
            return
        try:
            payload = self._settings_payload()
        except ValueError as error:
            self._set_status(str(error), error=True)
            return
        self.save_button.setEnabled(False)
        self._set_status("Saving settings…")

        def saved(status, body, error):
            self.save_button.setEnabled(True)
            if status != 200:
                self._set_status(
                    f"Could not save settings: {self._response_error(body, status) or error}",
                    error=True,
                )
                return
            requested_port = self.port_input.value()
            if requested_port == self.port:
                self._set_status("Settings saved.")
                self._load_feed()
                return
            self._save_port(requested_port)

        self._request("post", "/api/settings", payload, saved)

    @staticmethod
    def _response_error(body, status):
        try:
            return json.loads(body).get("error", f"HTTP {status}")
        except (json.JSONDecodeError, AttributeError):
            return f"HTTP {status}"

    def _save_port(self, requested_port):
        old_port = self.port
        self._set_status(f"Restarting Daylight on port {requested_port}…")

        def port_saved(status, body, error):
            if status != 200:
                self._set_status(
                    f"Settings were saved, but the port could not be changed: "
                    f"{self._response_error(body, status) or error}",
                    error=True,
                )
                return
            try:
                result = json.loads(body)
            except json.JSONDecodeError as exception:
                self._set_status(f"Invalid port response: {exception}", error=True)
                return
            if not result.get("restartRequired"):
                self._set_status(f"Daylight is already using port {requested_port}.")
                return
            self.port = requested_port
            self._wait_for_new_port(requested_port, old_port, attempts=40)

        self._request(
            "post",
            "/api/server-config",
            {"port": requested_port},
            port_saved,
            port=old_port,
        )

    def _wait_for_new_port(self, port, old_port, attempts):
        def check_port():
            request = QNetworkRequest(self._api_url("/api/settings", port))
            if hasattr(request, "setTransferTimeout"):
                request.setTransferTimeout(2000)
            reply = self.manager.get(request)

            def checked(status, body, error):
                if status == 200:
                    try:
                        self._populate_settings(json.loads(body))
                    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exception:
                        self._set_status(f"Invalid settings response: {exception}", error=True)
                        return
                    self._set_status(f"Daylight is running on port {port}.")
                    self._load_feed()
                elif attempts > 1:
                    QTimer.singleShot(500, lambda: self._wait_for_new_port(port, old_port, attempts - 1))
                else:
                    self.port = old_port
                    self._set_status(
                        f"Daylight did not respond on port {port}. Check the user service.",
                        error=True,
                    )

            reply.finished.connect(lambda: self._finish_request(reply, checked))

        QTimer.singleShot(500, check_port)

    def _load_feed(self):
        if self.feed_selector.count() == 0:
            return
        path = self.feed_selector.currentData()
        self.refresh_feeds_button.setEnabled(False)
        self.feed_updated.setText("Loading RSS headlines…")

        def loaded(status, body, error):
            self.refresh_feeds_button.setEnabled(True)
            if status != 200:
                self.feed_updated.setText(
                    f"Could not load this feed: {self._response_error(body, status) if status else error}"
                )
                self.feed_table.setRowCount(0)
                return
            try:
                updated, entries = self._parse_rss(body)
            except ET.ParseError as exception:
                self.feed_updated.setText(f"The RSS feed is invalid: {exception}")
                self.feed_table.setRowCount(0)
                return
            self.feed_updated.setText(
                f"{len(entries)} headlines · Feed updated {updated or 'recently'} · "
                "Double-click a headline to open its article."
            )
            self._populate_feed_table(entries)

        self._request("get", path, None, loaded)

    @staticmethod
    def _parse_rss(body):
        root = ET.fromstring(body)
        entries = []
        if root.tag == "rss":
            channel = root.find("channel")
            if channel is None:
                raise ET.ParseError("RSS channel is missing")
            updated = channel.findtext("lastBuildDate", "")
            for item in channel.findall("item"):
                entries.append({
                    "title": item.findtext("title", "(untitled)"),
                    "topic": ", ".join(category.text or "" for category in item.findall("category")),
                    "published": item.findtext("pubDate", ""),
                    "url": item.findtext("link", ""),
                })
            return updated, entries

        if root.tag != f"{ATOM_NAMESPACE}feed":
            raise ET.ParseError("Expected an RSS 2.0 or Atom feed")
        updated = root.findtext(f"{ATOM_NAMESPACE}updated", "")
        for item in root.findall(f"{ATOM_NAMESPACE}entry"):
            link_element = item.find(f"{ATOM_NAMESPACE}link")
            entries.append({
                "title": item.findtext(f"{ATOM_NAMESPACE}title", "(untitled)"),
                "topic": ", ".join(
                    category.get("label", category.get("term", ""))
                    for category in item.findall(f"{ATOM_NAMESPACE}category")
                ),
                "published": item.findtext(f"{ATOM_NAMESPACE}updated", ""),
                "url": link_element.get("href", "") if link_element is not None else "",
            })
        return updated, entries

    def _populate_feed_table(self, entries):
        self.feed_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            headline = QTableWidgetItem(entry["title"])
            headline.setData(Qt.ItemDataRole.UserRole, entry["url"])
            self.feed_table.setItem(row, 0, headline)
            self.feed_table.setItem(row, 1, QTableWidgetItem(entry["topic"]))
            self.feed_table.setItem(row, 2, QTableWidgetItem(entry["published"]))

    def _open_selected_headline(self, row, _column):
        item = self.feed_table.item(row, 0)
        link = item.data(Qt.ItemDataRole.UserRole) if item else ""
        parsed = urlsplit(link)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            QDesktopServices.openUrl(QUrl(link))
        else:
            self._set_status("This headline does not have a valid article link.", error=True)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Daylight Settings")
    app.setOrganizationName("Daylight")
    window = DaylightWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
