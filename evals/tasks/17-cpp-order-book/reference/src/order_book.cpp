// Limit order book with price-time priority.
//
// Data layout:
// - Each side keeps a sorted map from price to a price level. The map's first
//   entry is always the best price for that side (highest bid, lowest ask).
// - A price level holds a FIFO queue of resting orders plus the running total
//   of their remaining quantity, so depth queries are O(log P).
// - An id index maps each resting order id to its side, price, and queue
//   position, so cancel and amend are O(log P) and never scan the book.
// - Amend that increases quantity splices the order to the back of its own
//   level's list, which keeps every iterator valid.
//
// std::list iterators stay valid while other elements are inserted or erased,
// and std::map nodes never move, so index entries remain valid until the
// order itself leaves the book.
#include "order_book.hpp"

#include <algorithm>
#include <charconv>
#include <functional>
#include <iterator>
#include <limits>
#include <list>
#include <map>
#include <system_error>
#include <unordered_map>
#include <utility>

namespace ob {
namespace {

constexpr std::int64_t kMaxQuantity = std::numeric_limits<std::int64_t>::max();

struct RestingOrder {
    std::uint64_t id = 0;
    std::int64_t remaining = 0;
    std::uint64_t owner = 0;
};

using OrderQueue = std::list<RestingOrder>;

struct PriceLevel {
    OrderQueue queue;
    // Sum of `remaining` over `queue`; the overflow guard keeps it <= INT64_MAX.
    std::int64_t total = 0;
};

// Best price first: highest bid, lowest ask.
using BidLevels = std::map<std::int64_t, PriceLevel, std::greater<>>;
using AskLevels = std::map<std::int64_t, PriceLevel, std::less<>>;

struct Locator {
    Side side = Side::buy;
    std::int64_t price = 0;
    OrderQueue::iterator position;
};

using OrderIndex = std::unordered_map<std::uint64_t, Locator>;

// Returns true when a resting level at `level_price` is eligible to trade
// against the incoming order.
bool crosses(const OrderRequest& order, std::int64_t level_price) {
    if (order.type == OrderType::market) {
        return true;
    }
    return order.side == Side::buy ? level_price <= order.price : level_price >= order.price;
}

// Consumes eligible liquidity from `levels` (the side opposite the incoming
// order) in price-time priority. Updates `remaining` and appends trades.
// Returns true when matching stopped because the next maker has the same
// nonzero owner as the incoming order (self-trade prevention).
template <typename Levels>
bool match_against(Levels& levels, OrderIndex& index, const OrderRequest& order,
                   std::int64_t& remaining, std::vector<Trade>& trades) {
    while (remaining > 0 && !levels.empty()) {
        auto level_it = levels.begin();
        const std::int64_t level_price = level_it->first;
        if (!crosses(order, level_price)) {
            break;
        }
        PriceLevel& level = level_it->second;
        while (remaining > 0 && !level.queue.empty()) {
            RestingOrder& maker = level.queue.front();
            if (order.owner != 0 && maker.owner == order.owner) {
                return true;
            }
            const std::int64_t quantity = std::min(remaining, maker.remaining);
            trades.push_back(Trade{order.id, maker.id, level_price, quantity});
            remaining -= quantity;
            maker.remaining -= quantity;
            level.total -= quantity;
            if (maker.remaining == 0) {
                index.erase(maker.id);
                level.queue.pop_front();
            }
        }
        if (level.queue.empty()) {
            levels.erase(level_it);
        }
    }
    return false;
}

// Returns true when any resting order in `levels` is eligible to trade against
// the (post-only) incoming order, whatever its owner.
template <typename Levels>
bool would_cross(const Levels& levels, const OrderRequest& order) {
    return !levels.empty() && crosses(order, levels.begin()->first);
}

// Appends an order to the back of its price level and records its position.
template <typename Levels>
void rest_order(Levels& levels, OrderIndex& index, const OrderRequest& order,
                std::int64_t quantity) {
    PriceLevel& level = levels[order.price];
    level.queue.push_back(RestingOrder{order.id, quantity, order.owner});
    level.total += quantity;
    index.emplace(order.id, Locator{order.side, order.price, std::prev(level.queue.end())});
}

// Returns true when adding `quantity` to the level at `price` would push its
// total above INT64_MAX. Written as a subtraction so it never overflows.
template <typename Levels>
bool level_would_overflow(const Levels& levels, std::int64_t price, std::int64_t quantity) {
    const auto level_it = levels.find(price);
    return level_it != levels.end() && level_it->second.total > kMaxQuantity - quantity;
}

// Removes one resting order (by its locator) and drops its level when empty.
// Returns the remaining quantity the order still had.
template <typename Levels>
std::int64_t remove_resting(Levels& levels, const Locator& locator) {
    const auto level_it = levels.find(locator.price);
    PriceLevel& level = level_it->second;
    const std::int64_t remaining = locator.position->remaining;
    level.total -= remaining;
    level.queue.erase(locator.position);
    if (level.queue.empty()) {
        levels.erase(level_it);
    }
    return remaining;
}

// Sets the remaining quantity of one resting order. A larger quantity moves the
// order to the back of its level; a smaller or equal one keeps its place.
// Returns the previous remaining quantity.
template <typename Levels>
std::expected<std::int64_t, OrderError> amend_resting(Levels& levels, const Locator& locator,
                                                      std::int64_t quantity) {
    PriceLevel& level = levels.find(locator.price)->second;
    const std::int64_t previous = locator.position->remaining;
    // The rest of the level excludes this order's own current quantity.
    const std::int64_t others = level.total - previous;
    if (quantity > previous) {
        if (others > kMaxQuantity - quantity) {
            return std::unexpected(OrderError::quantity_overflow);
        }
        level.queue.splice(level.queue.end(), level.queue, locator.position);
    }
    locator.position->remaining = quantity;
    level.total = others + quantity;
    return previous;
}

template <typename Levels>
std::int64_t level_depth(const Levels& levels, std::int64_t price) {
    const auto level_it = levels.find(price);
    return level_it == levels.end() ? 0 : level_it->second.total;
}

}  // namespace

struct OrderBook::Impl {
    BidLevels bids;
    AskLevels asks;
    OrderIndex index;

    std::expected<SubmitResult, OrderError> submit(const OrderRequest& order) {
        // Validation order is part of the contract: first failing rule wins.
        if (order.quantity <= 0) {
            return std::unexpected(OrderError::invalid_quantity);
        }
        if (order.type != OrderType::market && order.price <= 0) {
            return std::unexpected(OrderError::invalid_price);
        }
        if (index.contains(order.id)) {
            return std::unexpected(OrderError::duplicate_id);
        }
        const bool can_rest = order.type == OrderType::limit || order.type == OrderType::post_only;
        if (can_rest) {
            // A same-side level at this price means the order cannot cross, so
            // checking before matching is exact: the whole quantity would rest.
            const bool overflow = order.side == Side::buy
                                      ? level_would_overflow(bids, order.price, order.quantity)
                                      : level_would_overflow(asks, order.price, order.quantity);
            if (overflow) {
                return std::unexpected(OrderError::quantity_overflow);
            }
        }

        SubmitResult result;
        if (order.type == OrderType::post_only) {
            const bool crossing =
                order.side == Side::buy ? would_cross(asks, order) : would_cross(bids, order);
            if (crossing) {
                return std::unexpected(OrderError::would_cross);
            }
            rest(order, order.quantity);
            result.resting = order.quantity;
            return result;
        }

        std::int64_t remaining = order.quantity;
        const bool self_trade = order.side == Side::buy
                                    ? match_against(asks, index, order, remaining, result.trades)
                                    : match_against(bids, index, order, remaining, result.trades);
        result.filled = order.quantity - remaining;

        if (remaining > 0) {
            if (order.type == OrderType::limit && !self_trade) {
                rest(order, remaining);
                result.resting = remaining;
            } else {
                result.cancelled = remaining;
            }
        }
        return result;
    }

    void rest(const OrderRequest& order, std::int64_t quantity) {
        if (order.side == Side::buy) {
            rest_order(bids, index, order, quantity);
        } else {
            rest_order(asks, index, order, quantity);
        }
    }

    std::expected<std::int64_t, OrderError> cancel(std::uint64_t id) {
        const auto found = index.find(id);
        if (found == index.end()) {
            return std::unexpected(OrderError::unknown_order);
        }
        const Locator locator = found->second;
        index.erase(found);
        return locator.side == Side::buy ? remove_resting(bids, locator)
                                         : remove_resting(asks, locator);
    }

    std::expected<std::int64_t, OrderError> amend(std::uint64_t id, std::int64_t quantity) {
        if (quantity <= 0) {
            return std::unexpected(OrderError::invalid_quantity);
        }
        const auto found = index.find(id);
        if (found == index.end()) {
            return std::unexpected(OrderError::unknown_order);
        }
        const Locator& locator = found->second;
        return locator.side == Side::buy ? amend_resting(bids, locator, quantity)
                                         : amend_resting(asks, locator, quantity);
    }
};

OrderBook::OrderBook() : impl_(std::make_unique<Impl>()) {}
OrderBook::~OrderBook() = default;
OrderBook::OrderBook(OrderBook&& other) noexcept = default;
OrderBook& OrderBook::operator=(OrderBook&& other) noexcept = default;

std::expected<SubmitResult, OrderError> OrderBook::submit(const OrderRequest& order) {
    return impl_->submit(order);
}

std::expected<std::int64_t, OrderError> OrderBook::cancel(std::uint64_t id) {
    return impl_->cancel(id);
}

std::expected<std::int64_t, OrderError> OrderBook::amend(std::uint64_t id, std::int64_t quantity) {
    return impl_->amend(id, quantity);
}

std::optional<std::int64_t> OrderBook::best_bid() const {
    if (impl_->bids.empty()) {
        return std::nullopt;
    }
    return impl_->bids.begin()->first;
}

std::optional<std::int64_t> OrderBook::best_ask() const {
    if (impl_->asks.empty()) {
        return std::nullopt;
    }
    return impl_->asks.begin()->first;
}

std::int64_t OrderBook::depth_at(Side side, std::int64_t price) const {
    return side == Side::buy ? level_depth(impl_->bids, price) : level_depth(impl_->asks, price);
}

std::size_t OrderBook::order_count() const {
    return impl_->index.size();
}

std::string format_trade(const Trade& trade) {
    std::string line = "TRADE ";
    line += std::to_string(trade.taker_id);
    line += ' ';
    line += std::to_string(trade.maker_id);
    line += ' ';
    line += std::to_string(trade.price);
    line += ' ';
    line += std::to_string(trade.quantity);
    return line;
}

std::string_view error_name(OrderError error) {
    switch (error) {
        case OrderError::invalid_quantity:
            return "invalid_quantity";
        case OrderError::invalid_price:
            return "invalid_price";
        case OrderError::duplicate_id:
            return "duplicate_id";
        case OrderError::quantity_overflow:
            return "quantity_overflow";
        case OrderError::unknown_order:
            return "unknown_order";
        case OrderError::would_cross:
            return "would_cross";
    }
    return "unknown_error";
}

namespace {

// Splits a line on runs of spaces and tabs; empty tokens are never produced.
std::vector<std::string_view> split_tokens(std::string_view line) {
    std::vector<std::string_view> tokens;
    std::size_t pos = 0;
    while (pos < line.size()) {
        while (pos < line.size() && (line[pos] == ' ' || line[pos] == '\t')) {
            ++pos;
        }
        const std::size_t start = pos;
        while (pos < line.size() && line[pos] != ' ' && line[pos] != '\t') {
            ++pos;
        }
        if (pos > start) {
            tokens.push_back(line.substr(start, pos - start));
        }
    }
    return tokens;
}

// Parses the whole token as a base-10 integer. std::from_chars accepts an
// optional '-' for signed types only, rejects '+' and whitespace, and reports
// out-of-range values, which is exactly the accepted grammar.
template <typename Number>
std::optional<Number> parse_number(std::string_view token) {
    Number value{};
    const char* first = token.data();
    const char* last = first + token.size();
    const auto [ptr, ec] = std::from_chars(first, last, value);
    if (ec != std::errc{} || ptr != last) {
        return std::nullopt;
    }
    return value;
}

std::optional<Side> parse_side(std::string_view token) {
    if (token == "BUY") {
        return Side::buy;
    }
    if (token == "SELL") {
        return Side::sell;
    }
    return std::nullopt;
}

// Builds an order request from the tokens of a LIMIT, IOC, POST, or MARKET line.
// Text orders always have owner 0.
std::optional<OrderRequest> parse_order(const std::vector<std::string_view>& tokens) {
    const std::string_view command = tokens.front();
    OrderRequest order;
    std::size_t quantity_slot = 4;
    if (command == "LIMIT" || command == "IOC" || command == "POST") {
        if (tokens.size() != 5) {
            return std::nullopt;
        }
        order.type = command == "LIMIT" ? OrderType::limit
                     : command == "IOC" ? OrderType::ioc
                                        : OrderType::post_only;
        const auto price = parse_number<std::int64_t>(tokens[3]);
        if (!price) {
            return std::nullopt;
        }
        order.price = *price;
    } else if (command == "MARKET") {
        if (tokens.size() != 4) {
            return std::nullopt;
        }
        order.type = OrderType::market;
        quantity_slot = 3;
    } else {
        return std::nullopt;
    }
    const auto id = parse_number<std::uint64_t>(tokens[1]);
    const auto side = parse_side(tokens[2]);
    const auto quantity = parse_number<std::int64_t>(tokens[quantity_slot]);
    if (!id || !side || !quantity) {
        return std::nullopt;
    }
    order.id = *id;
    order.side = *side;
    order.quantity = *quantity;
    return order;
}

void append_line(std::string& out, std::string_view line) {
    out += line;
    out += '\n';
}

void append_reject(std::string& out, std::uint64_t id, OrderError error) {
    out += "REJECT ";
    out += std::to_string(id);
    out += ' ';
    out += error_name(error);
    out += '\n';
}

void run_submit(OrderBook& book, const OrderRequest& order, std::string& out) {
    const auto result = book.submit(order);
    if (!result) {
        append_reject(out, order.id, result.error());
        return;
    }
    for (const Trade& trade : result->trades) {
        append_line(out, format_trade(trade));
    }
    out += "ACCEPT " + std::to_string(order.id) + " filled=" + std::to_string(result->filled) +
           " resting=" + std::to_string(result->resting) +
           " cancelled=" + std::to_string(result->cancelled) + '\n';
}

// Runs one non-blank command line; returns false when it is malformed.
bool run_line(OrderBook& book, const std::vector<std::string_view>& tokens, std::string& out) {
    if (tokens.front() == "CANCEL") {
        if (tokens.size() != 2) {
            return false;
        }
        const auto id = parse_number<std::uint64_t>(tokens[1]);
        if (!id) {
            return false;
        }
        const auto cancelled = book.cancel(*id);
        if (!cancelled) {
            append_reject(out, *id, cancelled.error());
        } else {
            out += "CANCELLED " + std::to_string(*id) + ' ' + std::to_string(*cancelled) + '\n';
        }
        return true;
    }
    if (tokens.front() == "AMEND") {
        if (tokens.size() != 3) {
            return false;
        }
        const auto id = parse_number<std::uint64_t>(tokens[1]);
        const auto quantity = parse_number<std::int64_t>(tokens[2]);
        if (!id || !quantity) {
            return false;
        }
        const auto amended = book.amend(*id, *quantity);
        if (!amended) {
            append_reject(out, *id, amended.error());
        } else {
            out += "AMENDED " + std::to_string(*id) + ' ' + std::to_string(*amended) + ' ' +
                   std::to_string(*quantity) + '\n';
        }
        return true;
    }
    const auto order = parse_order(tokens);
    if (!order) {
        return false;
    }
    run_submit(book, *order, out);
    return true;
}

}  // namespace

std::string run_commands(std::string_view script) {
    OrderBook book;
    std::string out;
    std::size_t line_number = 0;
    std::size_t pos = 0;
    while (pos < script.size()) {
        const std::size_t newline = script.find('\n', pos);
        const std::size_t end = newline == std::string_view::npos ? script.size() : newline;
        std::string_view line = script.substr(pos, end - pos);
        pos = newline == std::string_view::npos ? script.size() : newline + 1;
        ++line_number;
        if (line.ends_with('\r')) {
            line.remove_suffix(1);
        }
        const auto tokens = split_tokens(line);
        if (tokens.empty()) {
            continue;
        }
        if (!run_line(book, tokens, out)) {
            out += "ERR " + std::to_string(line_number) + " malformed\n";
        }
    }
    return out;
}

}  // namespace ob
