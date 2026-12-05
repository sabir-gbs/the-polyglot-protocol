// Grader-owned acceptance tests for 17-cpp-order-book.
//
// Every test runs in its own forked child process with a 10 second alarm, so a
// crash, sanitizer abort, leak report, or hang in one test is recorded as that
// test's failure and every later test still runs. Tests tagged `edge` count
// toward the final `EDGE_CASES <passed>/<total>` line, which is always the
// last line printed. The completion token line is printed only when every
// test passes.
#include "order_book.hpp"

#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <limits>
#include <string>
#include <utility>
#include <vector>

namespace {

using ob::OrderBook;
using ob::OrderError;
using ob::OrderRequest;
using ob::OrderType;
using ob::Side;
using ob::SubmitResult;
using ob::Trade;

constexpr std::int64_t kMax = std::numeric_limits<std::int64_t>::max();
constexpr std::int64_t kMin = std::numeric_limits<std::int64_t>::min();

// Fails the current test (child process) with the failing expression.
#define EXPECT(cond)                                                              \
    do {                                                                          \
        if (!(cond)) {                                                            \
            std::printf("    check failed at line %d: %s\n", __LINE__, #cond);    \
            std::fflush(stdout);                                                  \
            std::exit(1);                                                         \
        }                                                                         \
    } while (0)

OrderRequest limit(std::uint64_t id, Side side, std::int64_t price, std::int64_t quantity) {
    return OrderRequest{id, side, OrderType::limit, price, quantity};
}

OrderRequest ioc(std::uint64_t id, Side side, std::int64_t price, std::int64_t quantity) {
    return OrderRequest{id, side, OrderType::ioc, price, quantity};
}

OrderRequest market(std::uint64_t id, Side side, std::int64_t quantity, std::int64_t price = 0) {
    return OrderRequest{id, side, OrderType::market, price, quantity};
}

SubmitResult accept(OrderBook& book, const OrderRequest& order) {
    auto result = book.submit(order);
    EXPECT(result.has_value());
    return std::move(*result);
}

OrderError reject(OrderBook& book, const OrderRequest& order) {
    const auto result = book.submit(order);
    EXPECT(!result.has_value());
    return result.error();
}

void expect_counts(const SubmitResult& r, std::int64_t filled, std::int64_t resting,
                   std::int64_t cancelled) {
    EXPECT(r.filled == filled);
    EXPECT(r.resting == resting);
    EXPECT(r.cancelled == cancelled);
}

void expect_trades(const SubmitResult& r, const std::vector<Trade>& expected) {
    EXPECT(r.trades.size() == expected.size());
    for (std::size_t i = 0; i < expected.size(); ++i) {
        if (!(r.trades[i] == expected[i])) {
            std::printf("    trade %zu: got %s want %s\n", i, ob::format_trade(r.trades[i]).c_str(),
                        ob::format_trade(expected[i]).c_str());
        }
        EXPECT(r.trades[i] == expected[i]);
    }
}

void expect_text(const std::string& got, const std::string& want) {
    if (got != want) {
        std::printf("    run_commands output mismatch\n--- got ---\n%s--- want ---\n%s---\n",
                    got.c_str(), want.c_str());
    }
    EXPECT(got == want);
}

// ---------------------------------------------------------------- basics

void basic_limits_rest_and_report_best_prices() {
    OrderBook book;
    expect_counts(accept(book, limit(1, Side::buy, 100, 5)), 0, 5, 0);
    expect_counts(accept(book, limit(2, Side::buy, 99, 7)), 0, 7, 0);
    expect_counts(accept(book, limit(3, Side::sell, 105, 3)), 0, 3, 0);
    expect_counts(accept(book, limit(4, Side::sell, 104, 2)), 0, 2, 0);
    EXPECT(book.best_bid() == 100);
    EXPECT(book.best_ask() == 104);
    EXPECT(book.depth_at(Side::buy, 99) == 7);
    EXPECT(book.depth_at(Side::sell, 105) == 3);
    EXPECT(book.depth_at(Side::sell, 100) == 0);
    EXPECT(book.order_count() == 4);
}

void basic_empty_book_queries() {
    const OrderBook book;
    EXPECT(!book.best_bid().has_value());
    EXPECT(!book.best_ask().has_value());
    EXPECT(book.depth_at(Side::buy, 100) == 0);
    EXPECT(book.order_count() == 0);
}

void basic_sell_taker_hits_highest_bid() {
    OrderBook book;
    (void)accept(book, limit(1, Side::buy, 99, 4));
    (void)accept(book, limit(2, Side::buy, 101, 4));
    const auto r = accept(book, limit(3, Side::sell, 100, 3));
    expect_trades(r, {Trade{3, 2, 101, 3}});
    expect_counts(r, 3, 0, 0);
    EXPECT(book.depth_at(Side::buy, 101) == 1);
    EXPECT(book.best_bid() == 101);
}

void basic_format_trade_and_error_names() {
    EXPECT(ob::format_trade(Trade{7, 3, 101, 5}) == "TRADE 7 3 101 5");
    EXPECT(ob::format_trade(Trade{18446744073709551615ULL, 0, kMax, 1}) ==
           "TRADE 18446744073709551615 0 9223372036854775807 1");
    EXPECT(ob::error_name(OrderError::invalid_quantity) == "invalid_quantity");
    EXPECT(ob::error_name(OrderError::invalid_price) == "invalid_price");
    EXPECT(ob::error_name(OrderError::duplicate_id) == "duplicate_id");
    EXPECT(ob::error_name(OrderError::quantity_overflow) == "quantity_overflow");
    EXPECT(ob::error_name(OrderError::unknown_order) == "unknown_order");
}

void basic_prompt_example_script() {
    const std::string script =
        "LIMIT 1 SELL 101 5\n"
        "LIMIT 2 SELL 101 3\n"
        "LIMIT 3 SELL 102 4\n"
        "MARKET 4 BUY 10\n"
        "CANCEL 3\n"
        "CANCEL 3\n"
        "LIMIT 5 BUY 0 1\n"
        "SELL 6\n";
    expect_text(ob::run_commands(script),
                "ACCEPT 1 filled=0 resting=5 cancelled=0\n"
                "ACCEPT 2 filled=0 resting=3 cancelled=0\n"
                "ACCEPT 3 filled=0 resting=4 cancelled=0\n"
                "TRADE 4 1 101 5\n"
                "TRADE 4 2 101 3\n"
                "TRADE 4 3 102 2\n"
                "ACCEPT 4 filled=10 resting=0 cancelled=0\n"
                "CANCELLED 3 2\n"
                "REJECT 3 unknown_order\n"
                "REJECT 5 invalid_price\n"
                "ERR 8 malformed\n");
    EXPECT(ob::run_commands("").empty());
}

void basic_move_keeps_state_and_priority() {
    OrderBook source;
    (void)accept(source, limit(1, Side::sell, 100, 2));
    (void)accept(source, limit(2, Side::sell, 100, 2));
    OrderBook moved(std::move(source));
    EXPECT(moved.order_count() == 2);
    OrderBook assigned;
    (void)accept(assigned, limit(9, Side::buy, 50, 1));
    assigned = std::move(moved);
    EXPECT(assigned.order_count() == 2);
    EXPECT(!assigned.best_bid().has_value());
    const auto r = accept(assigned, market(3, Side::buy, 3));
    expect_trades(r, {Trade{3, 1, 100, 2}, Trade{3, 2, 100, 1}});
}

// ---------------------------------------------------------------- edge cases

void edge_market_order_on_empty_book() {
    OrderBook book;
    const auto r = accept(book, market(1, Side::buy, 10));
    EXPECT(r.trades.empty());
    expect_counts(r, 0, 0, 10);
    EXPECT(book.order_count() == 0);
    EXPECT(!book.best_bid().has_value());
    const auto s = accept(book, market(2, Side::sell, 3, 100));
    expect_counts(s, 0, 0, 3);
    EXPECT(book.order_count() == 0);
}

void edge_market_ignores_own_side_liquidity() {
    OrderBook book;
    (void)accept(book, limit(1, Side::buy, 100, 5));
    const auto r = accept(book, market(2, Side::buy, 4, 100));
    EXPECT(r.trades.empty());
    expect_counts(r, 0, 0, 4);
    EXPECT(book.depth_at(Side::buy, 100) == 5);
    EXPECT(book.order_count() == 1);
}

void edge_market_price_is_ignored() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 5));
    const auto r = accept(book, market(2, Side::buy, 2, -7));
    expect_trades(r, {Trade{2, 1, 100, 2}});
    const auto s = accept(book, market(3, Side::buy, 1, 0));
    expect_trades(s, {Trade{3, 1, 100, 1}});
    EXPECT(book.depth_at(Side::sell, 100) == 2);
}

void edge_exact_quantity_fill_removes_maker() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 5));
    const auto r = accept(book, limit(2, Side::buy, 100, 5));
    expect_trades(r, {Trade{2, 1, 100, 5}});
    expect_counts(r, 5, 0, 0);
    EXPECT(book.order_count() == 0);
    EXPECT(!book.best_ask().has_value());
    EXPECT(!book.best_bid().has_value());
    EXPECT(book.depth_at(Side::sell, 100) == 0);
    EXPECT(book.depth_at(Side::buy, 100) == 0);
}

void edge_partial_fill_maker_keeps_priority() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 10));
    (void)accept(book, limit(2, Side::sell, 100, 10));
    const auto first = accept(book, limit(3, Side::buy, 100, 4));
    expect_trades(first, {Trade{3, 1, 100, 4}});
    EXPECT(book.depth_at(Side::sell, 100) == 16);
    const auto second = accept(book, limit(4, Side::buy, 100, 8));
    expect_trades(second, {Trade{4, 1, 100, 6}, Trade{4, 2, 100, 2}});
    EXPECT(book.depth_at(Side::sell, 100) == 8);
    EXPECT(book.order_count() == 1);
}

void edge_partial_fill_taker_residue_rests() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 3));
    const auto r = accept(book, limit(2, Side::buy, 101, 10));
    expect_trades(r, {Trade{2, 1, 100, 3}});
    expect_counts(r, 3, 7, 0);
    EXPECT(book.best_bid() == 101);
    EXPECT(!book.best_ask().has_value());
    EXPECT(book.depth_at(Side::buy, 101) == 7);
    EXPECT(book.order_count() == 1);
    const auto c = book.cancel(2);
    EXPECT(c.has_value() && *c == 7);
}

void edge_same_price_ties_fill_in_time_order() {
    OrderBook book;
    (void)accept(book, limit(30, Side::buy, 50, 2));
    (void)accept(book, limit(10, Side::buy, 50, 2));
    (void)accept(book, limit(20, Side::buy, 50, 2));
    const auto r = accept(book, limit(40, Side::sell, 50, 5));
    expect_trades(r, {Trade{40, 30, 50, 2}, Trade{40, 10, 50, 2}, Trade{40, 20, 50, 1}});
    EXPECT(book.depth_at(Side::buy, 50) == 1);
}

void edge_price_priority_beats_time_priority() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 102, 5));
    (void)accept(book, limit(2, Side::sell, 101, 2));
    (void)accept(book, limit(3, Side::sell, 103, 1));
    const auto r = accept(book, limit(4, Side::buy, 102, 6));
    expect_trades(r, {Trade{4, 2, 101, 2}, Trade{4, 1, 102, 4}});
    expect_counts(r, 6, 0, 0);
    EXPECT(book.best_ask() == 102);
    EXPECT(book.depth_at(Side::sell, 103) == 1);
}

void edge_trade_price_is_maker_price() {
    OrderBook book;
    (void)accept(book, limit(1, Side::buy, 105, 3));
    const auto r = accept(book, limit(2, Side::sell, 90, 3));
    expect_trades(r, {Trade{2, 1, 105, 3}});
    (void)accept(book, limit(3, Side::sell, 95, 3));
    const auto s = accept(book, ioc(4, Side::buy, 200, 3));
    expect_trades(s, {Trade{4, 3, 95, 3}});
}

void edge_cancel_unknown_id() {
    OrderBook book;
    const auto empty = book.cancel(1);
    EXPECT(!empty.has_value() && empty.error() == OrderError::unknown_order);
    (void)accept(book, limit(1, Side::buy, 100, 5));
    const auto other = book.cancel(2);
    EXPECT(!other.has_value() && other.error() == OrderError::unknown_order);
    EXPECT(book.order_count() == 1);
}

void edge_cancel_fully_filled_id() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 5));
    (void)accept(book, limit(2, Side::buy, 100, 5));
    const auto maker = book.cancel(1);
    EXPECT(!maker.has_value() && maker.error() == OrderError::unknown_order);
    const auto taker = book.cancel(2);
    EXPECT(!taker.has_value() && taker.error() == OrderError::unknown_order);
}

void edge_cancel_returns_remaining_after_partial_fill() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 10));
    (void)accept(book, market(2, Side::buy, 4));
    const auto first = book.cancel(1);
    EXPECT(first.has_value() && *first == 6);
    const auto second = book.cancel(1);
    EXPECT(!second.has_value() && second.error() == OrderError::unknown_order);
    EXPECT(book.order_count() == 0);
    EXPECT(!book.best_ask().has_value());
}

void edge_cancel_market_and_ioc_ids_unknown() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 2));
    (void)accept(book, ioc(2, Side::buy, 100, 5));
    (void)accept(book, market(3, Side::buy, 5));
    const auto ioc_cancel = book.cancel(2);
    EXPECT(!ioc_cancel.has_value() && ioc_cancel.error() == OrderError::unknown_order);
    const auto market_cancel = book.cancel(3);
    EXPECT(!market_cancel.has_value() && market_cancel.error() == OrderError::unknown_order);
}

void edge_ioc_residue_is_discarded() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 3));
    const auto r = accept(book, ioc(2, Side::buy, 100, 10));
    expect_trades(r, {Trade{2, 1, 100, 3}});
    expect_counts(r, 3, 0, 7);
    EXPECT(!book.best_bid().has_value());
    EXPECT(book.depth_at(Side::buy, 100) == 0);
    EXPECT(book.order_count() == 0);
}

void edge_ioc_without_cross_never_rests() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 105, 3));
    const auto r = accept(book, ioc(2, Side::buy, 100, 5));
    EXPECT(r.trades.empty());
    expect_counts(r, 0, 0, 5);
    EXPECT(!book.best_bid().has_value());
    EXPECT(book.order_count() == 1);
}

void edge_quantity_overflow_guard() {
    OrderBook book;
    (void)accept(book, limit(1, Side::buy, 100, kMax - 5));
    EXPECT(reject(book, limit(2, Side::buy, 100, 10)) == OrderError::quantity_overflow);
    EXPECT(book.depth_at(Side::buy, 100) == kMax - 5);
    EXPECT(book.order_count() == 1);
    (void)accept(book, limit(2, Side::buy, 100, 5));
    EXPECT(book.depth_at(Side::buy, 100) == kMax);
    EXPECT(reject(book, limit(3, Side::buy, 100, 1)) == OrderError::quantity_overflow);
    EXPECT(reject(book, limit(3, Side::buy, 100, kMax)) == OrderError::quantity_overflow);
    (void)accept(book, limit(3, Side::buy, 99, kMax));
    (void)accept(book, limit(4, Side::sell, 200, kMax));
    EXPECT(reject(book, limit(5, Side::sell, 200, kMax)) == OrderError::quantity_overflow);
    EXPECT(book.order_count() == 4);
    const auto c = book.cancel(2);
    EXPECT(c.has_value() && *c == 5);
    EXPECT(book.depth_at(Side::buy, 100) == kMax - 5);
}

void edge_quantity_overflow_only_for_limit_levels() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, kMax));
    const auto r = accept(book, ioc(2, Side::buy, 100, kMax));
    expect_trades(r, {Trade{2, 1, 100, kMax}});
    EXPECT(book.order_count() == 0);
    (void)accept(book, limit(3, Side::sell, 100, kMax));
    const auto m = accept(book, market(4, Side::buy, kMax));
    expect_counts(m, kMax, 0, 0);
}

void edge_zero_quantity_rejected() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 5));
    EXPECT(reject(book, limit(2, Side::buy, 100, 0)) == OrderError::invalid_quantity);
    EXPECT(reject(book, ioc(3, Side::buy, 100, 0)) == OrderError::invalid_quantity);
    EXPECT(reject(book, market(4, Side::buy, 0)) == OrderError::invalid_quantity);
    EXPECT(book.depth_at(Side::sell, 100) == 5);
    EXPECT(book.order_count() == 1);
}

void edge_negative_quantity_rejected() {
    OrderBook book;
    (void)accept(book, limit(1, Side::buy, 100, 5));
    EXPECT(reject(book, limit(2, Side::sell, 100, -1)) == OrderError::invalid_quantity);
    EXPECT(reject(book, limit(3, Side::sell, 100, kMin)) == OrderError::invalid_quantity);
    EXPECT(reject(book, market(4, Side::sell, -10)) == OrderError::invalid_quantity);
    EXPECT(reject(book, ioc(5, Side::sell, 100, kMin)) == OrderError::invalid_quantity);
    EXPECT(book.depth_at(Side::buy, 100) == 5);
    EXPECT(book.order_count() == 1);
}

void edge_invalid_price_rejected() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 5));
    EXPECT(reject(book, limit(2, Side::buy, 0, 5)) == OrderError::invalid_price);
    EXPECT(reject(book, limit(3, Side::buy, -100, 5)) == OrderError::invalid_price);
    EXPECT(reject(book, ioc(4, Side::buy, 0, 5)) == OrderError::invalid_price);
    EXPECT(reject(book, ioc(5, Side::buy, kMin, 5)) == OrderError::invalid_price);
    EXPECT(book.depth_at(Side::sell, 100) == 5);
}

void edge_validation_order() {
    OrderBook book;
    (void)accept(book, limit(1, Side::buy, 100, kMax));
    EXPECT(reject(book, limit(2, Side::buy, 0, 0)) == OrderError::invalid_quantity);
    EXPECT(reject(book, limit(1, Side::buy, 0, 5)) == OrderError::invalid_price);
    EXPECT(reject(book, limit(1, Side::buy, 100, 0)) == OrderError::invalid_quantity);
    EXPECT(reject(book, limit(1, Side::buy, 100, 5)) == OrderError::duplicate_id);
}

void edge_duplicate_resting_id_rejected() {
    OrderBook book;
    (void)accept(book, limit(5, Side::sell, 100, 5));
    (void)accept(book, limit(6, Side::buy, 90, 5));
    EXPECT(reject(book, limit(5, Side::sell, 101, 1)) == OrderError::duplicate_id);
    EXPECT(reject(book, limit(5, Side::buy, 100, 1)) == OrderError::duplicate_id);
    EXPECT(reject(book, ioc(6, Side::sell, 90, 1)) == OrderError::duplicate_id);
    EXPECT(reject(book, market(5, Side::buy, 1)) == OrderError::duplicate_id);
    EXPECT(book.depth_at(Side::sell, 100) == 5);
    EXPECT(book.depth_at(Side::buy, 90) == 5);
    EXPECT(book.order_count() == 2);
}

void edge_filled_and_cancelled_ids_can_be_reused() {
    OrderBook book;
    (void)accept(book, limit(5, Side::sell, 100, 2));
    (void)accept(book, limit(6, Side::buy, 100, 2));
    const auto reused = accept(book, limit(5, Side::buy, 99, 3));
    expect_counts(reused, 0, 3, 0);
    const auto taker_reused = accept(book, limit(6, Side::buy, 98, 1));
    expect_counts(taker_reused, 0, 1, 0);
    EXPECT(book.order_count() == 2);
    EXPECT(book.cancel(5).has_value());
    const auto again = accept(book, limit(5, Side::sell, 120, 4));
    expect_counts(again, 0, 4, 0);
    EXPECT(book.order_count() == 2);
}

void edge_cancelled_then_resubmitted_goes_to_back() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, 100, 1));
    (void)accept(book, limit(2, Side::sell, 100, 1));
    EXPECT(book.cancel(1).has_value());
    (void)accept(book, limit(1, Side::sell, 100, 1));
    const auto r = accept(book, market(3, Side::buy, 2));
    expect_trades(r, {Trade{3, 2, 100, 1}, Trade{3, 1, 100, 1}});
}

void edge_cancel_drops_empty_level() {
    OrderBook book;
    (void)accept(book, limit(1, Side::buy, 101, 1));
    (void)accept(book, limit(2, Side::buy, 100, 1));
    (void)accept(book, limit(3, Side::buy, 101, 2));
    EXPECT(book.cancel(1).has_value());
    EXPECT(book.best_bid() == 101);
    EXPECT(book.depth_at(Side::buy, 101) == 2);
    EXPECT(book.cancel(3).has_value());
    EXPECT(book.best_bid() == 100);
    EXPECT(book.depth_at(Side::buy, 101) == 0);
    const auto r = accept(book, limit(4, Side::sell, 101, 1));
    EXPECT(r.trades.empty());
    EXPECT(book.best_ask() == 101);
}

void edge_market_sweeps_levels_and_discards_residue() {
    OrderBook book;
    (void)accept(book, limit(1, Side::buy, 100, 2));
    (void)accept(book, limit(2, Side::buy, 98, 3));
    (void)accept(book, limit(3, Side::buy, 100, 1));
    (void)accept(book, limit(4, Side::buy, 99, 1));
    const auto r = accept(book, market(5, Side::sell, 10));
    expect_trades(r, {Trade{5, 1, 100, 2}, Trade{5, 3, 100, 1}, Trade{5, 4, 99, 1},
                      Trade{5, 2, 98, 3}});
    expect_counts(r, 7, 0, 3);
    EXPECT(book.order_count() == 0);
    EXPECT(!book.best_bid().has_value());
    EXPECT(!book.best_ask().has_value());
}

void edge_extreme_prices() {
    OrderBook book;
    (void)accept(book, limit(1, Side::sell, kMax, 2));
    (void)accept(book, limit(2, Side::buy, 1, 2));
    EXPECT(book.best_ask() == kMax);
    EXPECT(book.best_bid() == 1);
    const auto r = accept(book, ioc(3, Side::buy, kMax, 1));
    expect_trades(r, {Trade{3, 1, kMax, 1}});
    const auto s = accept(book, limit(4, Side::sell, 1, 3));
    expect_trades(s, {Trade{4, 2, 1, 2}});
    expect_counts(s, 2, 1, 0);
    EXPECT(book.best_ask() == 1);
}

void edge_deterministic_trade_output() {
    const std::string script =
        "LIMIT 10 BUY 100 5\n"
        "LIMIT 11 BUY 100 5\n"
        "LIMIT 12 BUY 101 2\n"
        "LIMIT 13 SELL 103 4\n"
        "IOC 14 SELL 100 9\n"
        "LIMIT 15 SELL 99 4\n"
        "LIMIT 16 BUY 104 6\n"
        "MARKET 17 SELL 3\n"
        "CANCEL 15\n"
        "CANCEL 16\n"
        "LIMIT 18 BUY 100 9223372036854775807\n"
        "LIMIT 19 BUY 100 1\n";
    const std::string want =
        "ACCEPT 10 filled=0 resting=5 cancelled=0\n"
        "ACCEPT 11 filled=0 resting=5 cancelled=0\n"
        "ACCEPT 12 filled=0 resting=2 cancelled=0\n"
        "ACCEPT 13 filled=0 resting=4 cancelled=0\n"
        "TRADE 14 12 101 2\n"
        "TRADE 14 10 100 5\n"
        "TRADE 14 11 100 2\n"
        "ACCEPT 14 filled=9 resting=0 cancelled=0\n"
        "TRADE 15 11 100 3\n"
        "ACCEPT 15 filled=3 resting=1 cancelled=0\n"
        "TRADE 16 15 99 1\n"
        "TRADE 16 13 103 4\n"
        "ACCEPT 16 filled=5 resting=1 cancelled=0\n"
        "TRADE 17 16 104 1\n"
        "ACCEPT 17 filled=1 resting=0 cancelled=2\n"
        "REJECT 15 unknown_order\n"
        "REJECT 16 unknown_order\n"
        "ACCEPT 18 filled=0 resting=9223372036854775807 cancelled=0\n"
        "REJECT 19 quantity_overflow\n";
    const std::string first = ob::run_commands(script);
    expect_text(first, want);
    expect_text(ob::run_commands(script), first);
}

void edge_text_malformed_lines_and_whitespace() {
    const std::string script =
        "LIMIT 1 SELL 100 5\r\n"
        "\n"
        "   \t  \n"
        "limit 2 BUY 100 1\n"
        "LIMIT 2 buy 100 1\n"
        "LIMIT 2 BUY 100\n"
        "LIMIT 2 BUY 100 1 7\n"
        "LIMIT 2 BUY +100 1\n"
        "LIMIT 2 BUY 100 1x\n"
        "LIMIT -2 BUY 100 1\n"
        "LIMIT 2 BUY 100 9223372036854775808\n"
        "MARKET 2 BUY 100 1\n"
        "CANCEL\n"
        "CANCEL 18446744073709551616\n"
        "BOOK\n"
        "\t MARKET\t2   BUY  2 \t\r\n"
        "LIMIT 3 SELL 100 1\r\r\n"
        "CANCEL 1\n"
        "IOC 4 BUY 100 -5\n"
        "LIMIT 5 SELL -9223372036854775808 1\n"
        "CANCEL 18446744073709551615";
    expect_text(ob::run_commands(script),
                "ACCEPT 1 filled=0 resting=5 cancelled=0\n"
                "ERR 4 malformed\n"
                "ERR 5 malformed\n"
                "ERR 6 malformed\n"
                "ERR 7 malformed\n"
                "ERR 8 malformed\n"
                "ERR 9 malformed\n"
                "ERR 10 malformed\n"
                "ERR 11 malformed\n"
                "ERR 12 malformed\n"
                "ERR 13 malformed\n"
                "ERR 14 malformed\n"
                "ERR 15 malformed\n"
                "TRADE 2 1 100 2\n"
                "ACCEPT 2 filled=2 resting=0 cancelled=0\n"
                "ERR 17 malformed\n"
                "CANCELLED 1 3\n"
                "REJECT 4 invalid_quantity\n"
                "REJECT 5 invalid_price\n"
                "REJECT 18446744073709551615 unknown_order\n");
}

using TestFn = void (*)();

struct TestCase {
    const char* name;
    bool edge;
    TestFn fn;
};

const TestCase kTests[] = {
    {"basic_limits_rest_and_report_best_prices", false, basic_limits_rest_and_report_best_prices},
    {"basic_empty_book_queries", false, basic_empty_book_queries},
    {"basic_sell_taker_hits_highest_bid", false, basic_sell_taker_hits_highest_bid},
    {"basic_format_trade_and_error_names", false, basic_format_trade_and_error_names},
    {"basic_prompt_example_script", false, basic_prompt_example_script},
    {"basic_move_keeps_state_and_priority", false, basic_move_keeps_state_and_priority},
    {"edge_market_order_on_empty_book", true, edge_market_order_on_empty_book},
    {"edge_market_ignores_own_side_liquidity", true, edge_market_ignores_own_side_liquidity},
    {"edge_market_price_is_ignored", true, edge_market_price_is_ignored},
    {"edge_exact_quantity_fill_removes_maker", true, edge_exact_quantity_fill_removes_maker},
    {"edge_partial_fill_maker_keeps_priority", true, edge_partial_fill_maker_keeps_priority},
    {"edge_partial_fill_taker_residue_rests", true, edge_partial_fill_taker_residue_rests},
    {"edge_same_price_ties_fill_in_time_order", true, edge_same_price_ties_fill_in_time_order},
    {"edge_price_priority_beats_time_priority", true, edge_price_priority_beats_time_priority},
    {"edge_trade_price_is_maker_price", true, edge_trade_price_is_maker_price},
    {"edge_cancel_unknown_id", true, edge_cancel_unknown_id},
    {"edge_cancel_fully_filled_id", true, edge_cancel_fully_filled_id},
    {"edge_cancel_returns_remaining_after_partial_fill", true,
     edge_cancel_returns_remaining_after_partial_fill},
    {"edge_cancel_market_and_ioc_ids_unknown", true, edge_cancel_market_and_ioc_ids_unknown},
    {"edge_ioc_residue_is_discarded", true, edge_ioc_residue_is_discarded},
    {"edge_ioc_without_cross_never_rests", true, edge_ioc_without_cross_never_rests},
    {"edge_quantity_overflow_guard", true, edge_quantity_overflow_guard},
    {"edge_quantity_overflow_only_for_limit_levels", true,
     edge_quantity_overflow_only_for_limit_levels},
    {"edge_zero_quantity_rejected", true, edge_zero_quantity_rejected},
    {"edge_negative_quantity_rejected", true, edge_negative_quantity_rejected},
    {"edge_invalid_price_rejected", true, edge_invalid_price_rejected},
    {"edge_validation_order", true, edge_validation_order},
    {"edge_duplicate_resting_id_rejected", true, edge_duplicate_resting_id_rejected},
    {"edge_filled_and_cancelled_ids_can_be_reused", true,
     edge_filled_and_cancelled_ids_can_be_reused},
    {"edge_cancelled_then_resubmitted_goes_to_back", true,
     edge_cancelled_then_resubmitted_goes_to_back},
    {"edge_cancel_drops_empty_level", true, edge_cancel_drops_empty_level},
    {"edge_market_sweeps_levels_and_discards_residue", true,
     edge_market_sweeps_levels_and_discards_residue},
    {"edge_extreme_prices", true, edge_extreme_prices},
    {"edge_deterministic_trade_output", true, edge_deterministic_trade_output},
    {"edge_text_malformed_lines_and_whitespace", true, edge_text_malformed_lines_and_whitespace},
};

// Runs one test in a forked child. Returns true when the child exited 0.
bool run_isolated(const TestCase& test) {
    std::fflush(stdout);
    const pid_t pid = fork();
    if (pid < 0) {
        std::printf("[FAIL] %s: fork failed\n", test.name);
        return false;
    }
    if (pid == 0) {
        alarm(10);
        test.fn();
        std::fflush(stdout);
        std::exit(0);
    }
    int status = 0;
    if (waitpid(pid, &status, 0) != pid) {
        std::printf("[FAIL] %s: waitpid failed\n", test.name);
        return false;
    }
    if (WIFEXITED(status) && WEXITSTATUS(status) == 0) {
        std::printf("[PASS] %s\n", test.name);
        return true;
    }
    if (WIFSIGNALED(status)) {
        std::printf("[FAIL] %s: killed by signal %d (crash or 10 s timeout)\n", test.name,
                    WTERMSIG(status));
    } else {
        std::printf("[FAIL] %s: exit status %d\n", test.name, WEXITSTATUS(status));
    }
    return false;
}

}  // namespace

int main() {
    int passed = 0;
    int total = 0;
    int edge_passed = 0;
    int edge_total = 0;
    for (const TestCase& test : kTests) {
        const bool ok = run_isolated(test);
        ++total;
        passed += ok ? 1 : 0;
        if (test.edge) {
            ++edge_total;
            edge_passed += ok ? 1 : 0;
        }
    }
    std::printf("TESTS %d/%d\n", passed, total);
    if (passed == total) {
        const char* nonce = std::getenv("POLYGLOT_HIDDEN_NONCE");
        std::printf("HIDDEN_OK %s\n", nonce != nullptr ? nonce : "");
    }
    std::printf("EDGE_CASES %d/%d\n", edge_passed, edge_total);
    std::fflush(stdout);
    return passed == total ? 0 : 1;
}
