"""Spotify Jam invites are for display only. Never fetch or follow the link."""
import re

from sk_brand import APP_NAME

# Long desktop links have a session path. Spotify short links are
# opaque, so only the host can tell if a short link came from Invite.
_LINK = re.compile(
    r'https://(?:'
    r'open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-zA-Z]{2})?/)?(?:socialsession|jam)/[a-zA-Z0-9_-]{6,96}'
    r'|spotify\.(?:app\.)?link/[a-zA-Z0-9_-]{6,96})/?'
    r'(?:\?[a-zA-Z0-9_~.%-]+(?:=[a-zA-Z0-9_~.%+=:-]*)?'
    r'(?:&[a-zA-Z0-9_~.%-]+(?:=[a-zA-Z0-9_~.%+=:-]*)?)*)?'
)


def invite(link):
    return (type(link) is str and len(link) <= 512 and _LINK.fullmatch(link) is not None
            and not re.search(r'%(?![0-9A-Fa-f]{2})', link))


def ask_jam(parent, mode):
    """Ask the host for an invite on the cabinet, while this player stays active."""
    from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

    if not mode or not mode.jam_ready:
        return False
    dialog = QDialog(parent)
    dialog.setWindowTitle(f'{APP_NAME} • Spotify Jam')
    dialog.setStyleSheet("""
        QDialog { background: #0b1d1a; }
        QWidget { color: #f6fbf8; font-size: 15px; }
        QLabel#heading { font-size: 23px; font-weight: bold; }
        QLabel#note { color: #adc2bb; font-size: 14px; }
        QLineEdit, QPushButton { background: #182f2a; border: 1px solid #48645d;
                                 padding: 9px; border-radius: 6px; }
        QPushButton:focus, QLineEdit:focus { border-color: #48e58b; }
        QPushButton#show:enabled { color: #081613; background: #48e58b; font-weight: bold; }
        QPushButton:disabled { color: #adc2bb; }
    """)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 18, 22, 18)
    layout.setSpacing(12)
    heading = QLabel('Show a Spotify Jam invite')
    heading.setObjectName('heading')
    layout.addWidget(heading)
    help_text = QLabel('Start a Jam in Spotify. Choose Invite, then Share link. '
                       'Paste the link here with Ctrl+V or type it below.')
    help_text.setWordWrap(True)
    layout.addWidget(help_text)
    entry = QLineEdit()
    entry.setAccessibleName('Spotify Jam invite link')
    entry.setPlaceholderText('Spotify Jam invite link')
    layout.addWidget(entry)
    note = QLabel()
    note.setObjectName('note')
    note.setWordWrap(True)
    layout.addWidget(note)
    row = QHBoxLayout()
    row.addStretch()
    cancel = QPushButton('Cancel')
    cancel.setAutoDefault(False)
    cancel.clicked.connect(dialog.reject)
    row.addWidget(cancel)
    show = QPushButton('Show QR')
    show.setObjectName('show')
    show.setDefault(True)
    row.addWidget(show)
    layout.addLayout(row)

    def validate(text):
        valid = invite(text.strip())
        show.setEnabled(valid)
        if text.strip() and not valid:
            note.setText('Check the link and copy it from the Jam invite in Spotify.')
        else:
            note.setText('The QR code disappears when you leave Spotify mode.')

    def submit():
        if not mode.jam_ready:
            dialog.reject()
        elif mode.show_jam(entry.text().strip()):
            dialog.accept()
        else:
            note.setText('Could not create the QR code. Check the link and try again.')

    entry.textChanged.connect(validate)
    validate('')
    show.clicked.connect(submit)
    mode.finished.connect(dialog.reject)
    dialog.resize(min(510, parent.screen().availableGeometry().width() - 34), 256)
    entry.setFocus()
    try:
        return dialog.exec() == QDialog.DialogCode.Accepted
    finally:
        entry.clear()
        dialog.deleteLater()
