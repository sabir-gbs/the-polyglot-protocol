// Unit tests for the order book. Each test builds its own book; CHECK aborts
// on the first failure so the sanitizer build reports the exact line.
#include "order_book.hpp"
#include "test_check.hpp"

#include <cstdint>
#include <string>

namespace {

using ob::OrderBook;
using ob::OrderError;
using ob::OrderRequest;
using ob::OrderType;
using ob::Side;
using ob::Trade;

OrderRequest limit(std::uint64_t id, Side side, std::int64_t price, std::int64_t quantity) {
    return OrderRequest{id, side, OrderType::limit, price, quantity};
}

void test_resting_orders_set_best_prices() {
    OrderBook book;
    const auto bid = book.submit(limit(1, Side::buy, 100, 5));
    CHECK(bid.has_value() && bid->resting == 5 && bid->trades.empty());
    const auto ask = book.submit(limit(2, Side::sell, 102, 4));
    CHECK(ask.has_value() && ask->resting == 4);
    CHECK(book.best_bid() == 100);
    CHECK(book.best_ask() == 102);
    CHECK(book.depth_at(Side::buy, 100) == 5);
    CHECK(book.depth_at(Side::sell, 101) == 0);
    CHECK(book.order_count() == 2);
}

void test_crossing_limit_trades_at_maker_price() {
    OrderBook book;
    CHECK(book.submit(limit(1, Side::sell, 100, 5)).has_value());
    const auto r = book.submit(limit(2, Side::buy, 101, 3));
    CHECK(r.has_value());
    CHECK(r->trades.size() == 1);
    CHECK((r->trades[0] == Trade{2, 1, 100, 3}));
    CHECK(r->filled == 3 && r->resting == 0 && r->cancelled == 0);
    CHECK(book.depth_at(Side::sell, 100) == 2);
}

void test_time_priority_within_level() {
    OrderBook book;
    CHECK(book.submit(limit(1, Side::buy, 100, 2)).has_value());
    CHECK(book.submit(limit(2, Side::buy, 100, 2)).has_value());
    const auto r = book.submit(limit(3, Side::sell, 100, 3));
    CHECK(r.has_value() && r->trades.size() == 2);
    CHECK((r->trades[0] == Trade{3, 1, 100, 2}));
    CHECK((r->trades[1] == Trade{3, 2, 100, 1}));
}

void test_ioc_never_rests() {
    OrderBook book;
    CHECK(book.submit(limit(1, Side::sell, 100, 2)).has_value());
    const auto r = book.submit(OrderRequest{2, Side::buy, OrderType::ioc, 100, 5});
    CHECK(r.has_value() && r->filled == 2 && r->cancelled == 3 && r->resting == 0);
    CHECK(!book.best_bid().has_value());
    CHECK(book.order_count() == 0);
}

void test_market_sweeps_book() {
    OrderBook book;
    CHECK(book.submit(limit(1, Side::sell, 100, 2)).has_value());
    CHECK(book.submit(limit(2, Side::sell, 101, 2)).has_value());
    const auto r = book.submit(OrderRequest{3, Side::buy, OrderType::market, 0, 3});
    CHECK(r.has_value() && r->trades.size() == 2);
    CHECK((r->trades[1] == Trade{3, 2, 101, 1}));
    CHECK(book.best_ask() == 101);
}

void test_rejections() {
    OrderBook book;
    const auto zero = book.submit(limit(1, Side::buy, 100, 0));
    CHECK(!zero.has_value() && zero.error() == OrderError::invalid_quantity);
    const auto bad_price = book.submit(limit(1, Side::buy, 0, 5));
    CHECK(!bad_price.has_value() && bad_price.error() == OrderError::invalid_price);
    CHECK(book.submit(limit(1, Side::buy, 100, 5)).has_value());
    const auto dup = book.submit(limit(1, Side::buy, 99, 5));
    CHECK(!dup.has_value() && dup.error() == OrderError::duplicate_id);
    CHECK(book.order_count() == 1);
}

void test_cancel_resting_and_unknown() {
    OrderBook book;
    CHECK(book.submit(limit(1, Side::sell, 100, 5)).has_value());
    const auto ok = book.cancel(1);
    CHECK(ok.has_value() && *ok == 5);
    CHECK(!book.best_ask().has_value());
    const auto again = book.cancel(1);
    CHECK(!again.has_value() && again.error() == OrderError::unknown_order);
}

void test_post_only_rests_or_rejects() {
    OrderBook book;
    CHECK(book.submit(limit(1, Side::sell, 101, 5)).has_value());
    const auto rests = book.submit(OrderRequest{2, Side::buy, OrderType::post_only, 100, 4});
    CHECK(rests.has_value() && rests->resting == 4 && rests->trades.empty());
    const auto crossing = book.submit(OrderRequest{3, Side::buy, OrderType::post_only, 101, 1});
    CHECK(!crossing.has_value() && crossing.error() == OrderError::would_cross);
    CHECK(book.order_count() == 2);
    CHECK(book.best_bid() == 100);
}

void test_amend_decrease() {
    OrderBook book;
    CHECK(book.submit(limit(1, Side::buy, 100, 10)).has_value());
    const auto amended = book.amend(1, 4);
    CHECK(amended.has_value() && *amended == 10);
    CHECK(book.depth_at(Side::buy, 100) == 4);
    const auto unknown = book.amend(2, 4);
    CHECK(!unknown.has_value() && unknown.error() == OrderError::unknown_order);
    const auto zero = book.amend(1, 0);
    CHECK(!zero.has_value() && zero.error() == OrderError::invalid_quantity);
}

void test_self_trade_prevention_cancels_taker() {
    OrderBook book;
    CHECK(book.submit(OrderRequest{1, Side::sell, OrderType::limit, 100, 2, 7}).has_value());
    CHECK(book.submit(OrderRequest{2, Side::sell, OrderType::limit, 100, 2, 7}).has_value());
    const auto other = book.submit(OrderRequest{3, Side::buy, OrderType::market, 0, 1, 8});
    CHECK(other.has_value() && other->filled == 1);
    const auto own = book.submit(OrderRequest{4, Side::buy, OrderType::market, 0, 5, 7});
    CHECK(own.has_value() && own->trades.empty() && own->cancelled == 5);
    CHECK(book.depth_at(Side::sell, 100) == 3);
}

void test_text_interface() {
    const std::string out = ob::run_commands(
        "LIMIT 1 SELL 100 2\n"
        "LIMIT 2 BUY 100 1\n"
        "CANCEL 9\n"
        "HELLO\n"
        "POST 3 SELL 100 4\n"
        "AMEND 3 2\n"
        "POST 4 BUY 100 1\n");
    CHECK(out ==
          "ACCEPT 1 filled=0 resting=2 cancelled=0\n"
          "TRADE 2 1 100 1\n"
          "ACCEPT 2 filled=1 resting=0 cancelled=0\n"
          "REJECT 9 unknown_order\n"
          "ERR 4 malformed\n"
          "ACCEPT 3 filled=0 resting=4 cancelled=0\n"
          "AMENDED 3 4 2\n"
          "REJECT 4 would_cross\n");
    CHECK(ob::format_trade(Trade{7, 3, 101, 5}) == "TRADE 7 3 101 5");
    CHECK(ob::error_name(OrderError::duplicate_id) == "duplicate_id");
}

}  // namespace

int main() {
    test_resting_orders_set_best_prices();
    test_crossing_limit_trades_at_maker_price();
    test_time_priority_within_level();
    test_ioc_never_rests();
    test_market_sweeps_book();
    test_rejections();
    test_cancel_resting_and_unknown();
    test_post_only_rests_or_rejects();
    test_amend_decrease();
    test_self_trade_prevention_cancels_taker();
    test_text_interface();
    return 0;
}
