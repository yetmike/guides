// Go contender: standard library only (net/http + encoding/json).
package main

import (
	"encoding/json"
	"log"
	"net/http"
	"strconv"
)

type message struct {
	Message string `json:"message"`
}

type item struct {
	ID    int      `json:"id"`
	Name  string   `json:"name"`
	Price int      `json:"price"`
	Tags  []string `json:"tags"`
}

func items() []item {
	out := make([]item, 0, 100)
	for i := range 100 {
		out = append(out, item{ID: i, Name: "item-" + strconv.Itoa(i), Price: i * 7 % 1000, Tags: []string{"red", "blue"}})
	}
	return out
}

func writeJSON(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	if err := json.NewEncoder(w).Encode(v); err != nil {
		log.Print(err)
	}
}

func main() {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /json", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, message{Message: "Hello, World!"})
	})
	mux.HandleFunc("GET /items", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, items())
	})
	log.Fatal(http.ListenAndServe(":8080", mux))
}
