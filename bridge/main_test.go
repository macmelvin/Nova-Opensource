package main

import (
	"os"
	"testing"
)

func TestDirectPathKeepsTheQuery(t *testing.T) {
	got := extractDirectPathFromURL("https://mmg.whatsapp.net/o1/v/t24/f2/m1/abc?ccb=9-4&oh=x&oe=y")
	if want := "/o1/v/t24/f2/m1/abc?ccb=9-4&oh=x&oe=y"; got != want {
		t.Fatalf("got %q, want %q", got, want)
	}
}

func TestStoreIndexesMessagesByChat(t *testing.T) {
	start, _ := os.Getwd()
	if err := os.Chdir(t.TempDir()); err != nil {
		t.Fatal(err)
	}
	defer os.Chdir(start)
	store, err := NewMessageStore()
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	var count int
	if err := store.db.QueryRow("SELECT COUNT(*) FROM sqlite_master WHERE name = 'nova_messages_chat'").Scan(&count); err != nil || count != 1 {
		t.Fatalf("index missing: %d %v", count, err)
	}
}
