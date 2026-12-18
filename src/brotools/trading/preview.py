"""Read-only preparation of a proposed manual trade."""

from dataclasses import dataclass

from ..broker import AccountType, Broker, BrokerError, ConnectionState, Instrument, PriceIncrement
from ..risk.instruments import listing_block_reason
from ..risk.preview import TradePreviewRequest


@dataclass(frozen=True)
class QualifiedPreview:
    instrument: Instrument | None = None
    increments: tuple[PriceIncrement, ...] = ()
    problem: str | None = None


async def qualify_preview(broker: Broker, request: TradePreviewRequest) -> QualifiedPreview:
    status = broker.status
    if status.state is not ConnectionState.CONNECTED:
        return QualifiedPreview(problem="Instrument lookup requires an IBKR paper connection")
    if status.account_type is not AccountType.PAPER or not (status.account_id or "").startswith("D"):
        return QualifiedPreview(problem="Instrument lookup requires an IBKR paper account")

    instrument = None
    try:
        matches = await broker.find_instruments(request.symbol)
        instrument = next((item for item in matches if item.broker_id == request.broker_id), None)
        if instrument is None:
            return QualifiedPreview(problem="The contract ID does not match the exact IBKR symbol")
        if listing_block_reason(instrument) or instrument.currency != "USD":
            return QualifiedPreview(instrument=instrument)
        increments = await broker.price_increments(instrument)
    except BrokerError as error:
        return QualifiedPreview(instrument=instrument, problem=str(error))

    if broker.status is not status:
        return QualifiedPreview(problem="The IBKR connection changed during lookup; preview again")
    return QualifiedPreview(instrument=instrument, increments=increments)
