"""
Modern Dark Theme Styling for PySide6 Desktop GUI.
Clean typography, high-contrast badges, sleek controls, and responsive feedback.
"""

DARK_THEME_QSS = """
QMainWindow, QDialog {
    background-color: #121418;
    color: #E2E8F0;
    font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
    font-size: 13px;
}

QWidget {
    color: #E2E8F0;
    font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
}

/* Card Containers */
QFrame.metric-card {
    background-color: #1A1F26;
    border: 1px solid #2D3748;
    border-radius: 8px;
    padding: 12px;
}

QFrame.metric-card:hover {
    border: 1px solid #3B82F6;
}

/* Labels */
QLabel {
    color: #E2E8F0;
}

QLabel.metric-title {
    color: #94A3B8;
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.5px;
}

QLabel.metric-value {
    color: #F8FAFC;
    font-size: 20px;
    font-weight: 700;
}

QLabel.section-header {
    color: #F8FAFC;
    font-size: 15px;
    font-weight: 700;
    margin-bottom: 4px;
}

/* Buttons */
QPushButton {
    background-color: #2D3748;
    color: #F8FAFC;
    border: 1px solid #4A5568;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: 600;
    font-size: 12px;
}

QPushButton:hover {
    background-color: #3A475A;
    border-color: #718096;
}

QPushButton:pressed {
    background-color: #1E2530;
}

QPushButton:disabled {
    background-color: #1A1F26;
    color: #4A5568;
    border-color: #2D3748;
}

QPushButton.primary-btn {
    background-color: #2563EB;
    border: 1px solid #3B82F6;
    color: #FFFFFF;
}

QPushButton.primary-btn:hover {
    background-color: #1D4ED8;
    border-color: #60A5FA;
}

QPushButton.success-btn {
    background-color: #059669;
    border: 1px solid #10B981;
    color: #FFFFFF;
}

QPushButton.success-btn:hover {
    background-color: #047857;
}

QPushButton.warning-btn {
    background-color: #D97706;
    border: 1px solid #F59E0B;
    color: #FFFFFF;
}

QPushButton.warning-btn:hover {
    background-color: #B45309;
}

QPushButton.danger-btn {
    background-color: #DC2626;
    border: 1px solid #EF4444;
    color: #FFFFFF;
}

QPushButton.danger-btn:hover {
    background-color: #B91C1C;
}

/* Inputs & Combo Boxes */
QLineEdit, QComboBox, QTextEdit, QSpinBox {
    background-color: #1A1F26;
    border: 1px solid #374151;
    border-radius: 6px;
    color: #F9FAFB;
    padding: 6px 10px;
    selection-background-color: #2563EB;
}

QLineEdit:focus, QComboBox:focus, QTextEdit:focus, QSpinBox:focus {
    border: 1px solid #3B82F6;
    background-color: #1E2530;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 25px;
    border-left: 1px solid #374151;
}

/* Tables */
QTableWidget {
    background-color: #161B22;
    border: 1px solid #28313E;
    border-radius: 6px;
    gridline-color: #232B36;
    selection-background-color: #1E3A8A;
    selection-color: #FFFFFF;
}

QTableWidget::item {
    padding: 6px;
}

QTableWidget::item:selected {
    background-color: #1E3A8A;
}

QHeaderView::section {
    background-color: #1F2733;
    color: #94A3B8;
    padding: 8px 6px;
    font-weight: 600;
    font-size: 11px;
    border: none;
    border-bottom: 2px solid #2D3748;
    text-transform: uppercase;
}

/* Trees */
QTreeWidget {
    background-color: #161B22;
    border: 1px solid #28313E;
    border-radius: 6px;
    color: #E2E8F0;
    padding: 6px;
}

QTreeWidget::item {
    padding: 6px;
    border-radius: 4px;
}

QTreeWidget::item:hover {
    background-color: #212936;
}

QTreeWidget::item:selected {
    background-color: #1E3A8A;
    color: #FFFFFF;
}

/* Progress Bar */
QProgressBar {
    background-color: #1E2530;
    border: 1px solid #2D3748;
    border-radius: 6px;
    text-align: center;
    color: #FFFFFF;
    font-weight: 600;
    height: 18px;
}

QProgressBar::chunk {
    background-color: #2563EB;
    border-radius: 5px;
}

/* Scrollbars */
QScrollBar:vertical {
    border: none;
    background: #121418;
    width: 10px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #374151;
    min-height: 20px;
    border-radius: 5px;
}

QScrollBar::handle:vertical:hover {
    background: #4B5563;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

/* Tabs */
QTabWidget::pane {
    border: 1px solid #2D3748;
    background-color: #161B22;
    border-radius: 6px;
    top: -1px;
}

QTabBar::tab {
    background-color: #1A1F26;
    color: #94A3B8;
    padding: 8px 16px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 2px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #161B22;
    color: #38BDF8;
    border: 1px solid #2D3748;
    border-bottom-color: #161B22;
}

QTabBar::tab:hover:!selected {
    background-color: #232B36;
    color: #E2E8F0;
}

/* Checkbox */
QCheckBox {
    spacing: 8px;
    color: #E2E8F0;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #4B5563;
    border-radius: 4px;
    background-color: #1A1F26;
}

QCheckBox::indicator:checked {
    background-color: #2563EB;
    border-color: #3B82F6;
}
"""
