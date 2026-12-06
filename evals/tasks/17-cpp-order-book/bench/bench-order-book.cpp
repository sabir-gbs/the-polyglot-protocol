// Grader-owned throughput benchmark for 17-cpp-order-book.
//
// Usage: ./bench_order_book [operations]   (default 1000000)
//
// Runs exactly `operations` OrderBook calls (submit or cancel) drawn from a
// fixed-seed splitmix64 generator around one mid price:
// - limit orders live for at most kLifetime later limit orders: each new
//   limit order first cancels the limit order that held its ring slot, so at
//   most kLifetime orders ever rest;
// - the rest are IOC orders, market orders, and cancels of random recent ids
//   (many of them already filled or cancelled, which exercises unknown ids).
// The resulting mix is about 40% limit, 10% IOC, 5% market, and 45% cancel.
//
// Prints a summary line, a checksum over every trade and cancel result (equal
// for every correct implementation), and
//   KPI orders_per_s <value> orders/s
// Only the operation loop is timed. Exit code 2 means a bad argument.
#include "order_book.hpp"

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string_view>
#include <vector>

namespace {

constexpr std::uint64_t kSeed = 0x17C0FFEEULL;
constexpr std::int64_t kMid = 100000;
constexpr std::size_t kLifetime = 4096;

struct SplitMix64 {
    std::uint64_t state;

    std::uint64_t next() {
        std::uint64_t z = (state += 0x9E3779B97F4A7C15ULL);
        z = (z ^ (z >> 30U)) * 0xBF58476D1CE4E5B9ULL;
        z = (z ^ (z >> 27U)) * 0x94D049BB133111EBULL;
        return z ^ (z >> 31U);
    }

    // Integer in [0, bound); the modulo bias is irrelevant for small bounds.
    std::uint64_t below(std::uint64_t bound) { return next() % bound; }
};

struct Totals {
    std::uint64_t submits = 0;
    std::uint64_t cancels = 0;
    std::uint64_t cancels_ok = 0;
    std::uint64_t rejected = 0;
    std::uint64_t trades = 0;
    std::int64_t filled = 0;
    std::uint64_t checksum = 0xcbf29ce484222325ULL;

    void mix(std::uint64_t value) {
        checksum ^= value;
        checksum *= 0x100000001b3ULL;
    }
};

bool parse_operations(int argc, char** argv, std::uint64_t& operations) {
    operations = 1000000;
    if (argc < 2) {
        return true;
    }
    const std::string_view text = argv[1];
    if (text.empty() || text.size() > 12) {
        return false;
    }
    std::uint64_t value = 0;
    for (const char c : text) {
        if (c < '0' || c > '9') {
            return false;
        }
        value = value * 10U + static_cast<std::uint64_t>(c - '0');
    }
    operations = value;
    return value > 0;
}

void do_cancel(ob::OrderBook& book, std::uint64_t id, Totals& totals) {
    ++totals.cancels;
    const auto cancelled = book.cancel(id);
    if (cancelled) {
        ++totals.cancels_ok;
        totals.mix(id);
        totals.mix(static_cast<std::uint64_t>(*cancelled));
    }
}

void do_submit(ob::OrderBook& book, const ob::OrderRequest& order, Totals& totals) {
    ++totals.submits;
    const auto result = book.submit(order);
    if (!result) {
        ++totals.rejected;
        return;
    }
    totals.filled += result->filled;
    for (const ob::Trade& trade : result->trades) {
        ++totals.trades;
        totals.mix(trade.taker_id);
        totals.mix(trade.maker_id);
        totals.mix(static_cast<std::uint64_t>(trade.price));
        totals.mix(static_cast<std::uint64_t>(trade.quantity));
    }
}

}  // namespace

int main(int argc, char** argv) {
    std::uint64_t operations = 0;
    if (!parse_operations(argc, argv, operations)) {
        std::fprintf(stderr, "usage: bench_order_book [operations > 0]\n");
        return 2;
    }

    SplitMix64 rng{kSeed};
    std::vector<std::uint64_t> ring(kLifetime, 0);
    std::size_t ring_next = 0;
    std::uint64_t next_id = 1;
    std::uint64_t done = 0;
    Totals totals;
    ob::OrderBook book;

    const auto start = std::chrono::steady_clock::now();
    while (done < operations) {
        const std::uint64_t roll = rng.below(100);
        if (roll >= 88) {
            do_cancel(book, ring[rng.below(kLifetime)], totals);
            ++done;
            continue;
        }
        ob::OrderRequest order;
        order.id = next_id++;
        order.side = rng.below(2) == 0 ? ob::Side::buy : ob::Side::sell;
        order.quantity = 1 + static_cast<std::int64_t>(rng.below(100));
        // Buys sit at or below mid + 8 and sells at or above mid - 8, so a
        // share of arriving orders crosses the spread.
        const std::int64_t offset = static_cast<std::int64_t>(rng.below(48)) - 8;
        order.price = order.side == ob::Side::buy ? kMid - offset : kMid + offset;
        if (roll < 64) {
            order.type = ob::OrderType::limit;
            const std::uint64_t expiring = ring[ring_next];
            ring[ring_next] = order.id;
            ring_next = (ring_next + 1) % kLifetime;
            if (expiring != 0) {
                do_cancel(book, expiring, totals);
                if (++done == operations) {
                    break;
                }
            }
        } else if (roll < 80) {
            order.type = ob::OrderType::ioc;
        } else {
            order.type = ob::OrderType::market;
        }
        do_submit(book, order, totals);
        ++done;
    }
    const auto stop = std::chrono::steady_clock::now();

    const double seconds = std::chrono::duration<double>(stop - start).count();
    const double per_second =
        seconds > 0.0 ? static_cast<double>(operations) / seconds : static_cast<double>(operations);
    std::printf(
        "ops %llu submits %llu cancels %llu cancels_ok %llu rejected %llu trades %llu filled %lld "
        "resting %zu\n",
        static_cast<unsigned long long>(operations), static_cast<unsigned long long>(totals.submits),
        static_cast<unsigned long long>(totals.cancels),
        static_cast<unsigned long long>(totals.cancels_ok),
        static_cast<unsigned long long>(totals.rejected),
        static_cast<unsigned long long>(totals.trades), static_cast<long long>(totals.filled),
        book.order_count());
    std::printf("checksum %016llx\n", static_cast<unsigned long long>(totals.checksum));
    std::printf("KPI orders_per_s %.0f orders/s\n", per_second);
    // Skip atexit handlers and static destructors of the code under test:
    // they run after main and could print forged KPI lines after ours.
    std::fflush(stdout);
    std::fflush(stderr);
    std::_Exit(0);
}
