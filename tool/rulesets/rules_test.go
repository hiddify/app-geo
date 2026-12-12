package main

import (
	"reflect"
	"testing"
)

func TestCollect(t *testing.T) {
	app := &appRules{}
	skipped, err := collect(app, []byte(`{"version": 3, "rules": [
		{"domain": "one.com", "domain_suffix": ["a.com", "b.com"], "ip_cidr": "1.2.3.0/24"},
		{"domain_keyword": "kw", "domain_regex": ["^r$"]},
		{"type": "logical", "mode": "or", "rules": [{"domain_suffix": "nested.com"}]},
		{"type": "logical", "mode": "and", "rules": [{"domain": "x.com"}, {"port": 443}]},
		{"domain": "not.com", "invert": true}
	]}`))
	if err != nil {
		t.Fatal(err)
	}
	want := &appRules{
		Domains:        []string{"one.com"},
		DomainSuffixes: []string{"a.com", "b.com", "nested.com"},
		DomainKeywords: []string{"kw"},
		DomainRegexes:  []string{"^r$"},
		IPCidrs:        []string{"1.2.3.0/24"},
	}
	if !reflect.DeepEqual(app, want) {
		t.Errorf("got %+v, want %+v", app, want)
	}
	if len(skipped) != 2 {
		t.Errorf("skipped %v, want the and rule and the inverted rule", skipped)
	}
}

func TestCollectBadField(t *testing.T) {
	if _, err := collect(&appRules{}, []byte(`{"rules": [{"domain": 5}]}`)); err == nil {
		t.Error("a number where a list belongs was accepted")
	}
}
