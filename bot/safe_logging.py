"""Keep diagnostics independent of request data, SQL values and exceptions."""
import logging
import sys

from loguru import logger


_EVENTS = {
    "CryptoBot error",
    "Marzban API error",
    "Platega API error",
    "activation_failed",
    "already_claimed",
    "already_paid",
    "amount_mismatch",
    "bonus_failed",
    "callback_failed",
    "check_failed",
    "confirmed",
    "create_failed",
    "created",
    "invalid_credentials",
    "invalid_id",
    "invalid_payload",
    "invoice_created",
    "invoice_failed",
    "invoice_mismatch",
    "plan_mismatch",
    "promo_failed",
    "proxy_failed",
    "request_failed",
    "transaction_mismatch",
    "unknown_payment",
    "unknown_status",
    "unknown_transaction",
    "wrong_method",
}


def safe_record(record):
    # Arbitrary messages, args, bound objects and exception tracebacks are unsafe.
    extra = record["extra"]
    parts = [f"{record['name']}.{record['function']}:{record['line']}"]
    if record["message"] in _EVENTS:
        parts.append(record["message"])
    for field in ("http_status", "payment_id"):
        if type(extra.get(field)) is int and 0 <= extra[field] < 2**63:
            parts.append(f"{field}={extra[field]}")
    error = record["exception"]
    if error and error.type:
        parts.append(error.type.__name__)
    elif sys.exc_info()[0]:
        parts.append(sys.exc_info()[0].__name__)
    record.update(message=" ".join(parts), exception=None, extra={})


def library_record(*args, **kwargs):
    record = logging.LogRecord(*args, **kwargs)
    # Uvicorn, asyncio, aiogram, SQLAlchemy etc. can include complete requests.
    error = record.exc_info
    location = f"{record.module}.{record.funcName}:{record.lineno}"
    if error and error[0]:
        location += " " + error[0].__name__
    record.msg, record.args = location, ()
    record.exc_info = record.exc_text = record.stack_info = None
    return record


def configure_logging():
    logger.configure(patcher=safe_record)
    logging.getLogger("uvicorn.access").disabled = True
    logging.setLogRecordFactory(library_record)
    sys.excepthook = lambda kind, value, tb: logger.opt(exception=(kind, value, tb)).critical("Unhandled")
