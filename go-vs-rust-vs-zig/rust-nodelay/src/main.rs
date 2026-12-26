// Rust contender with one change: TCP_NODELAY on every connection (axum 0.8 leaves Nagle on; Go and http.zig turn it off).
use axum::{Json, Router, routing::get, serve::ListenerExt};
use serde::Serialize;

#[derive(Serialize)]
struct Message {
    message: &'static str,
}

#[derive(Serialize)]
struct Item {
    id: u32,
    name: String,
    price: u32,
    tags: Vec<&'static str>,
}

async fn json() -> Json<Message> {
    Json(Message { message: "Hello, World!" })
}

async fn items() -> Json<Vec<Item>> {
    let v = (0..100)
        .map(|i| Item { id: i, name: format!("item-{i}"), price: i * 7 % 1000, tags: vec!["red", "blue"] })
        .collect();
    Json(v)
}

#[tokio::main]
async fn main() {
    let app = Router::new().route("/json", get(json)).route("/items", get(items));
    let listener = tokio::net::TcpListener::bind("0.0.0.0:8080")
        .await
        .unwrap()
        .tap_io(|tcp| {
            let _ = tcp.set_nodelay(true);
        });
    axum::serve(listener, app).await.unwrap();
}
