// Zig contender: http.zig (httpz), the most used Zig HTTP server library, std.json for JSON.
const std = @import("std");
const httpz = @import("httpz");

const Item = struct {
    id: u32,
    name: []const u8,
    price: u32,
    tags: []const []const u8,
};

const tags = [_][]const u8{ "red", "blue" };

pub fn main(init: std.process.Init) !void {
    const allocator = init.gpa;
    var server = try httpz.Server(void).init(init.io, allocator, .{
        .address = .all(8080),
        // one worker per core, the same as Go and tokio pick for 2 cores; everything else is the default
        .workers = .{ .count = 2 },
    }, {});
    defer {
        server.stop();
        server.deinit();
    }
    var router = try server.router(.{});
    router.get("/json", json, .{});
    router.get("/items", items, .{});
    try server.listen();
}

fn json(_: *httpz.Request, res: *httpz.Response) !void {
    try res.json(.{ .message = "Hello, World!" }, .{});
}

fn items(_: *httpz.Request, res: *httpz.Response) !void {
    const list = try res.arena.alloc(Item, 100);
    for (list, 0..) |*it, i| {
        const n: u32 = @intCast(i);
        it.* = .{ .id = n, .name = try std.fmt.allocPrint(res.arena, "item-{d}", .{n}), .price = n * 7 % 1000, .tags = &tags };
    }
    try res.json(list, .{});
}
