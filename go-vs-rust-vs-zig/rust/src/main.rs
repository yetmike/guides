// Rust contender: axum on tokio (the most used Rust web framework), serde for JSON.
use axum::{Json, Router, routing::get};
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
    let listener = tokio::net::TcpListener::bind("0.0.0.0:8080").await.unwrap();
    axum::serve(listener, app).await.unwrap();
}
