// Generate the Blood delimiter tables from Go's public Unicode data.
// Run go run scripts/generate-delimiter-unicode.go > src/delimiter_unicode.blood.
// The resulting regex engine does not depend on Go at runtime.
package main

import (
	"fmt"
	"sort"
	"strings"
	"unicode"
)

type interval struct{ first, last rune }

func normalized(name string) string {
	return strings.Map(func(r rune) rune {
		switch r {
		case ' ', '-', '_':
			return -1
		default:
			return unicode.ToLower(r)
		}
	}, name)
}

func intervals(contains func(rune) bool) []interval {
	var result []interval
	for start := rune(0); start <= unicode.MaxRune; start++ {
		if !contains(start) {
			continue
		}
		end := start
		for end < unicode.MaxRune && contains(end+1) {
			end++
		}
		result = append(result, interval{start, end})
		start = end
	}
	return result
}

func main() {
	fmt.Println("namespace b4b.delimiter_unicode")
	fmt.Printf("\n// Unicode %s data. Regenerate with scripts/generate-delimiter-unicode.go.\n", unicode.Version)
	fmt.Println("// Each interval stores two six-digit hexadecimal scalar values, inclusive.")
	fmt.Println("pub fn property(name: str) -> Option<str> {")
	fmt.Println("    match name {")

	categoryNames := make(map[string][]string)
	for category := range unicode.Categories {
		categoryNames[category] = []string{normalized(category)}
	}
	for alias, category := range unicode.CategoryAliases {
		categoryNames[category] = append(categoryNames[category], normalized(alias))
	}
	for _, name := range sortedKeys(categoryNames) {
		table := unicode.Categories[name]
		emit(categoryNames[name], intervals(func(r rune) bool { return unicode.Is(table, r) }))
	}
	for _, name := range sortedKeys(unicode.Scripts) {
		table := unicode.Scripts[name]
		emit([]string{normalized(name)}, intervals(func(r rune) bool { return unicode.Is(table, r) }))
	}

	emit([]string{"ascii"}, []interval{{0, 127}})
	emit([]string{"any"}, []interval{{0, unicode.MaxRune}})
	emit([]string{"assigned"}, intervals(func(r rune) bool { return !unicode.Is(unicode.Categories["Cn"], r) }))
	fmt.Println("        _ => .None,")
	fmt.Println("    }")
	fmt.Println("}")

	keys := make(map[rune]rune)
	aliases := make(map[rune][]rune)
	for scalar := rune(0); scalar <= unicode.MaxRune; scalar++ {
		other := unicode.SimpleFold(scalar)
		if other > scalar {
			class := []rune{scalar}
			for candidate := other; candidate != scalar; candidate = unicode.SimpleFold(candidate) {
				class = append(class, candidate)
			}
			sort.Slice(class, func(i, j int) bool { return class[i] < class[j] })
			if class[0] == scalar {
				aliases[scalar] = class[1:]
				for _, value := range class[1:] {
					keys[value] = scalar
				}
			}
		}
	}

	fmt.Println("\n// Pairs encode a scalar and the smallest member of its simple-fold class.")
	fmt.Print("pub const FOLD_KEYS: str = \"")
	for _, scalar := range sortedKeys(keys) {
		fmt.Printf("%06x%06x", scalar, keys[scalar])
	}
	fmt.Println("\"")

	fmt.Println("\n// Reverse simple-fold aliases, grouped by canonical scalar.")
	fmt.Print("pub const FOLD_ALIASES: str = \"")
	for _, scalar := range sortedKeys(aliases) {
		for _, value := range aliases[scalar] {
			fmt.Printf("%06x%06x", scalar, value)
		}
	}
	fmt.Println("\"")
	emitMatchingData()
}

func emitMatchingData() {
	fmt.Println("\n// Matcher lowercase ranges encode first scalar, distance, stride, and its lowercase.")
	fmt.Print("pub const LOWER_RANGES: str = r#\"")
	record := 0
	for first := rune(128); first <= unicode.MaxRune; first++ {
		lower := unicode.ToLower(first)
		if lower == first {
			continue
		}
		stride := rune(1)
		if unicode.ToLower(first+1) == first+1 && unicode.ToLower(first+2) == lower+2 {
			stride = 2
		}
		end := first
		for end+stride-first <= 255 && unicode.ToLower(end+stride) == lower+end+stride-first {
			if stride == 2 && unicode.ToLower(end+1) != end+1 {
				break
			}
			end += stride
		}
		if record > 0 && record%8 == 0 {
			fmt.Println()
		}
		fmt.Printf("%06x%02x%x%06x", first, end-first, stride, lower)
		first = end
		record++
	}
	fmt.Println("\"#")

	fmt.Println("\n// Matcher transition classes encode first scalar, last scalar, and class.")
	fmt.Print("pub const MATCH_KINDS: str = r#\"")
	record = 0
	for first := rune(128); first <= unicode.MaxRune; first++ {
		kind := matchKind(first)
		if kind == 0 {
			continue
		}
		end := first
		for end < unicode.MaxRune && matchKind(end+1) == kind {
			end++
		}
		if record > 0 && record%8 == 0 {
			fmt.Println()
		}
		fmt.Printf("%06x%06x%x", first, end, kind)
		first = end
		record++
	}
	fmt.Println("\"#")
}

func matchKind(r rune) int {
	switch {
	case unicode.IsLower(r):
		return 4
	case unicode.IsUpper(r):
		return 5
	case unicode.IsNumber(r):
		return 6
	case unicode.IsLetter(r):
		return 7
	default:
		return 0
	}

}

func sortedKeys[K ~int32 | ~string, V any](data map[K]V) []K {
	keys := make([]K, 0, len(data))
	for k := range data {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool { return keys[i] < keys[j] })
	return keys
}

func emit(names []string, ranges []interval) {
	sort.Strings(names)
	for i, name := range names {
		names[i] = fmt.Sprintf("%q", name)
	}
	fmt.Printf("        %s => .Some(\"", strings.Join(names, " | "))
	for _, span := range ranges {
		fmt.Printf("%06x%06x", span.first, span.last)
	}
	fmt.Println("\"),")
}
