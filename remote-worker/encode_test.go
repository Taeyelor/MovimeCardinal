package main

import (
	"os"
	"testing"
)

func TestApplyFontMatchesTheServer(t *testing.T) {
	source, err := os.ReadFile("testdata/sample.ass")
	if err != nil {
		t.Fatal(err)
	}
	expected, err := os.ReadFile("testdata/sample.expected.ass")
	if err != nil {
		t.Fatal(err)
	}
	if result := string(applyFont(source)); result != string(expected) {
		t.Fatalf("applyFont differs from the server implementation:\n%s", result)
	}
}
