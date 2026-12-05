// Locked public API for the limit order book task. Do not modify this file;
// implement every declaration below in src/order_book.cpp.
#pragma once

#include <cstddef>
#include <cstdint>
#include <expected>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace ob {

enum class Side : std::uint8_t { buy, sell };

enum class OrderType : std::uint8_t { limit, ioc, market, post_only };

enum class OrderError : std::uint8_t {
    invalid_quantity,
    invalid_price,
    duplicate_id,
    quantity_overflow,
    unknown_order,
    would_cross,
};

struct Trade {
    std::uint64_t taker_id = 0;
    std::uint64_t maker_id = 0;
    std::int64_t price = 0;
    std::int64_t quantity = 0;

    friend bool operator==(const Trade&, const Trade&) = default;
};

struct OrderRequest {
    std::uint64_t id = 0;
    Side side = Side::buy;
    OrderType type = OrderType::limit;
    std::int64_t price = 0;
    std::int64_t quantity = 0;
    std::uint64_t owner = 0;
};

struct SubmitResult {
    std::vector<Trade> trades;
    std::int64_t filled = 0;
    std::int64_t resting = 0;
    std::int64_t cancelled = 0;
};

class OrderBook {
public:
    OrderBook();
    ~OrderBook();
    OrderBook(OrderBook&& other) noexcept;
    OrderBook& operator=(OrderBook&& other) noexcept;
    OrderBook(const OrderBook&) = delete;
    OrderBook& operator=(const OrderBook&) = delete;

    [[nodiscard]] std::expected<SubmitResult, OrderError> submit(const OrderRequest& order);
    [[nodiscard]] std::expected<std::int64_t, OrderError> cancel(std::uint64_t id);
    [[nodiscard]] std::expected<std::int64_t, OrderError> amend(std::uint64_t id,
                                                                std::int64_t quantity);

    [[nodiscard]] std::optional<std::int64_t> best_bid() const;
    [[nodiscard]] std::optional<std::int64_t> best_ask() const;
    [[nodiscard]] std::int64_t depth_at(Side side, std::int64_t price) const;
    [[nodiscard]] std::size_t order_count() const;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

[[nodiscard]] std::string format_trade(const Trade& trade);
[[nodiscard]] std::string_view error_name(OrderError error);
[[nodiscard]] std::string run_commands(std::string_view script);

}  // namespace ob
