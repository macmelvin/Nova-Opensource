package main

import (
	"os"
	"testing"
	"time"

	waProto "go.mau.fi/whatsmeow/binary/proto"
	"google.golang.org/protobuf/proto"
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

func TestSentMessageIsSavedAndKeepsTheChatName(t *testing.T) {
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
	chat := "6500000001@s.whatsapp.net"
	if err := store.StoreChat(chat, "Test Person", time.Now().Add(-time.Hour)); err != nil {
		t.Fatal(err)
	}
	msg := &waProto.Message{Conversation: proto.String("hello from here")}
	if err := store.StoreSent("ID1", chat, "6500000002", time.Now(), msg); err != nil {
		t.Fatal(err)
	}
	var content, name string
	var mine bool
	if err := store.db.QueryRow("SELECT m.content, m.is_from_me, c.name FROM messages m JOIN chats c ON c.jid = m.chat_jid WHERE m.id = 'ID1'").Scan(&content, &mine, &name); err != nil {
		t.Fatal(err)
	}
	if content != "hello from here" || !mine || name != "Test Person" {
		t.Fatalf("got %q mine=%v name=%q", content, mine, name)
	}
}

func TestReactionIsKeptAndCanBeTakenBack(t *testing.T) {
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
	count := func() (n int) {
		if err := store.db.QueryRow("SELECT COUNT(*) FROM reactions").Scan(&n); err != nil {
			t.Fatal(err)
		}
		return n
	}
	for _, emoji := range []string{"a", "b"} { // a second one replaces the first
		if err := store.StoreReaction("chat", "ID1", "them", emoji); err != nil {
			t.Fatal(err)
		}
	}
	if count() != 1 {
		t.Fatalf("want one reaction, got %d", count())
	}
	if err := store.StoreReaction("chat", "ID1", "them", ""); err != nil {
		t.Fatal(err)
	}
	if count() != 0 {
		t.Fatalf("want none, got %d", count())
	}
}
