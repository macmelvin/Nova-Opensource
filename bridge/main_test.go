package main

import "testing"

func TestDirectPathKeepsTheQuery(t *testing.T) {
	got := extractDirectPathFromURL("https://mmg.whatsapp.net/o1/v/t24/f2/m1/abc?ccb=9-4&oh=x&oe=y")
	if want := "/o1/v/t24/f2/m1/abc?ccb=9-4&oh=x&oe=y"; got != want {
		t.Fatalf("got %q, want %q", got, want)
	}
}
