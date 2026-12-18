"""M2-T1 conversion of IBKR symbol matches and qualified contract details."""

import pytest
from ib_async import Contract, ContractDetails

from brotools.broker import BrokerError, InstrumentKind
from brotools.broker.instruments import qualified_stocks


def test_symbol_matches_keep_cross_listings_but_not_prefixes_or_derivatives():
    matches = [
        ContractDetails(contract=Contract(conId=1, symbol="SHOP", secType="STK", currency="USD")),
        ContractDetails(contract=Contract(conId=2, symbol="SHOP", secType="STK", currency="CAD")),
        ContractDetails(contract=Contract(conId=1, symbol="SHOP", secType="STK", currency="USD")),
        ContractDetails(contract=Contract(conId=3, symbol="SHOP", secType="OPT")),
        ContractDetails(contract=Contract(conId=4, symbol="SHOPX", secType="STK")),
        ContractDetails(),
    ]
    assert [result.broker_id for result in qualified_stocks(matches, "SHOP")] == ["1", "2"]
    assert qualified_stocks(matches, "MISSING") == []


def test_qualified_etf_uses_primary_listing_instead_of_routing_exchange():
    detail = ContractDetails(
        contract=Contract(
            conId=17, symbol="SPY", secType="STK",
            exchange="SMART", primaryExchange="ARCA", currency="USD",
        ),
        stockType="ETF",
    )
    [match] = qualified_stocks([detail, detail], "SPY")
    assert (match.broker_id, match.exchange, match.kind) == ("17", "ARCA", InstrumentKind.ETF)


def test_routing_exchange_cannot_establish_a_listing():
    canadian = ContractDetails(contract=Contract(
        conId=31, symbol="SHOP", secType="STK",
        exchange="NYSE", primaryExchange="TSE", currency="USD",
    ))
    unknown = ContractDetails(contract=Contract(
        conId=32, symbol="SHOP", secType="STK", exchange="NYSE", currency="USD",
    ))
    canadian_match, unknown_match = qualified_stocks([canadian, unknown], "SHOP")
    assert canadian_match.exchange == "TSE"
    assert unknown_match.exchange is None


def test_qualification_rejects_conflicting_listing_identity():
    details = [
        ContractDetails(contract=Contract(
            conId=31, symbol="SHOP", secType="STK", primaryExchange=venue, currency="USD",
        ))
        for venue in ("TSE", "NYSE")
    ]
    with pytest.raises(BrokerError, match="conflicting details for SHOP contract 31"):
        qualified_stocks(details, "SHOP")
