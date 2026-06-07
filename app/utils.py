import os
import sys
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime, date
from .database import config


def ensure_directories():
    storage = config.get('storage', {})
    dirs = [
        storage.get('qr_codes_dir', './data/qr_codes'),
        storage.get('reports_dir', './data/reports'),
        storage.get('exports_dir', './data/exports'),
        storage.get('logs_dir', './data/logs'),
    ]
    for d in dirs:
        if not os.path.isabs(d):
            d = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', d)
        os.makedirs(d, exist_ok=True)
    return dirs


def get_logger(name='asset_management'):
    ensure_directories()
    logs_dir = config.get('storage', {}).get('logs_dir', './data/logs')
    if not os.path.isabs(logs_dir):
        logs_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', logs_dir)

    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    file_handler = RotatingFileHandler(
        os.path.join(logs_dir, f'{name}.log'),
        maxBytes=50 * 1024 * 1024,
        backupCount=30,
        encoding='utf-8'
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    return logger


def format_date(d):
    if isinstance(d, datetime):
        return d.strftime('%Y-%m-%d')
    if isinstance(d, date):
        return d.strftime('%Y-%m-%d')
    if isinstance(d, str):
        return d
    return ''


def format_datetime(dt):
    if isinstance(dt, datetime):
        return dt.strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(dt, date):
        return dt.strftime('%Y-%m-%d 00:00:00')
    if isinstance(dt, str):
        return dt
    return ''


def format_amount(amount):
    if amount is None:
        return '0.00'
    return f'{float(amount):,.2f}'


def get_period_str(d):
    if isinstance(d, (datetime, date)):
        return d.strftime('%Y-%m')
    if isinstance(d, str) and len(d) >= 7:
        return d[:7]
    return datetime.now().strftime('%Y-%m')


def get_quarter(dt=None):
    if dt is None:
        dt = datetime.now()
    year = dt.year
    q = (dt.month - 1) // 3 + 1
    return year, q, f'{year}Q{q}'
