package main

import (
	"reflect"
	"strings"
	"testing"
)

// sing-box writes a list of one value as the value alone; such a field must not be lost.
func TestAddRulesKeepsSingleValues(t *testing.T) {
	set := `{"version":3,"rules":[
		{"domain":"one.example","domain_suffix":["a.example","b.example"],"ip_cidr":"192.0.2.0/24"},
		{"type":"logical","mode":"or","rules":[{"domain_keyword":"kw"},{"domain_regex":["^x$"]}]}
	]}`
	app := &appRules{}
	skipped, err := addRules(app, []byte(set))
	if err != nil || len(skipped) != 0 {
		t.Fatal(skipped, err)
	}
	want := &appRules{
		Domains:        []string{"one.example"},
		DomainSuffixes: []string{"a.example", "b.example"},
		DomainKeywords: []string{"kw"},
		DomainRegexes:  []string{"^x$"},
		IPCidrs:        []string{"192.0.2.0/24"},
	}
	if !reflect.DeepEqual(app, want) {
		t.Fatalf("got %+v, want %+v", app, want)
	}
}

// An inverted rule or a logical "and" matches something else than its values: it is left out and reported.
func TestAddRulesSkipsRulesThatAreNotLists(t *testing.T) {
	set := `{"version":3,"rules":[
		{"domain":"not.example","invert":true},
		{"type":"logical","mode":"and","rules":[{"domain":"a.example"},{"ip_cidr":"192.0.2.0/24"}]},
		{"domain":"ok.example"}
	]}`
	app := &appRules{}
	skipped, err := addRules(app, []byte(set))
	if err != nil {
		t.Fatal(err)
	}
	if len(skipped) != 2 || !reflect.DeepEqual(app.Domains, []string{"ok.example"}) || len(app.IPCidrs) != 0 {
		t.Fatalf("skipped %q, app %+v", skipped, app)
	}
}

// A rule with another condition (a port, a process) matches less than its sites, and an empty one has lost its
// sites: both are left out and reported, not flattened.
func TestAddRulesSkipsRulesWithOtherConditions(t *testing.T) {
	set := `{"version":3,"rules":[
		{"domain":"a.example","port":443},
		{"process_name":"x"},
		{},
		{"domain":"ok.example"}
	]}`
	app := &appRules{}
	skipped, err := addRules(app, []byte(set))
	if err != nil {
		t.Fatal(err)
	}
	if len(skipped) != 3 || !reflect.DeepEqual(app.Domains, []string{"ok.example"}) {
		t.Fatalf("skipped %q, app %+v", skipped, app)
	}
}

func TestAddRulesFailsOnBadJSON(t *testing.T) {
	if _, err := addRules(&appRules{}, []byte(`{"rules":[{"domain":5}]}`)); err == nil {
		t.Fatal("want an error")
	}
}

// The report names where in the set a left-out or broken rule is, also inside a logical rule.
func TestAddRulesNamesTheRule(t *testing.T) {
	set := `{"version":3,"rules":[
		{"domain":"ok.example"},
		{"type":"logical","mode":"or","rules":[{"domain":"a.example"},{"domain":"b.example","invert":true}]}
	]}`
	skipped, err := addRules(&appRules{}, []byte(set))
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(skipped, []string{"rules[1].rules[1]: inverted rule left out"}) {
		t.Fatalf("skipped %q", skipped)
	}
	_, err = addRules(&appRules{}, []byte(`{"rules":[{"domain":"a.example"},{"type":"logical","mode":"or","rules":[{"domain":5}]}]}`))
	if err == nil || !strings.HasPrefix(err.Error(), "rules[1].rules[0]: ") {
		t.Fatalf("got %v, want an error naming rules[1].rules[0]", err)
	}
}
