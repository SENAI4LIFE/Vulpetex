"""Mathematical symbols of the symbol palette, grouped by category.

Each entry names the LaTeX command, the character that shows it on screen and the package that
defines the command, empty when LaTeX itself does.
"""

from __future__ import annotations

from dataclasses import dataclass

from .i18n import mark


@dataclass(frozen=True)
class Symbol:
    command: str
    character: str
    package: str = ""


def _symbols(entries: str, package: str = "") -> tuple[Symbol, ...]:
    """Build symbols from ``name character`` pairs separated by spaces."""
    parts = entries.split()
    pairs = zip(parts[::2], parts[1::2], strict=True)
    return tuple(Symbol("\\" + name, character, package) for name, character in pairs)


CATEGORIES: tuple[tuple[str, tuple[Symbol, ...]], ...] = (
    (
        mark("Greek letters"),
        _symbols(
            "alpha α beta β gamma γ delta δ epsilon ϵ varepsilon ε zeta ζ eta η theta θ "
            "vartheta ϑ iota ι kappa κ lambda λ mu μ nu ν xi ξ pi π varpi ϖ rho ρ varrho ϱ "
            "sigma σ varsigma ς tau τ upsilon υ phi ϕ varphi φ chi χ psi ψ omega ω Gamma Γ "
            "Delta Δ Theta Θ Lambda Λ Xi Ξ Pi Π Sigma Σ Upsilon Υ Phi Φ Psi Ψ Omega Ω"
        ),
    ),
    (
        mark("Operators"),
        _symbols(
            "pm ± mp ∓ times × div ÷ cdot ⋅ ast ∗ star ⋆ circ ∘ bullet ∙ oplus ⊕ ominus ⊖ "
            "otimes ⊗ oslash ⊘ odot ⊙ cap ∩ cup ∪ sqcap ⊓ sqcup ⊔ vee ∨ wedge ∧ setminus ∖ "
            "dagger † ddagger ‡ amalg ⨿ sum ∑ prod ∏ coprod ∐ int ∫ oint ∮ bigcup ⋃ bigcap ⋂ "
            "bigoplus ⨁ bigotimes ⨂ bigvee ⋁ bigwedge ⋀ surd √"
        )
        + _symbols("iint ∬ iiint ∭", "amsmath"),
    ),
    (
        mark("Relations"),
        _symbols(
            "leq ≤ geq ≥ neq ≠ approx ≈ equiv ≡ sim ∼ simeq ≃ cong ≅ propto ∝ ll ≪ gg ≫ "
            "prec ≺ succ ≻ preceq ⪯ succeq ⪰ subset ⊂ supset ⊃ subseteq ⊆ supseteq ⊇ in ∈ "
            "ni ∋ notin ∉ perp ⊥ parallel ∥ mid ∣ models ⊨ vdash ⊢ dashv ⊣ asymp ≍ doteq ≐"
        )
        + _symbols("leqslant ⩽ geqslant ⩾ subsetneq ⊊ supsetneq ⊋ lesssim ≲ gtrsim ≳", "amssymb"),
    ),
    (
        mark("Arrows"),
        _symbols(
            "leftarrow ← rightarrow → to → leftrightarrow ↔ Leftarrow ⇐ Rightarrow ⇒ "
            "Leftrightarrow ⇔ iff ⟺ mapsto ↦ longmapsto ⟼ longleftarrow ⟵ longrightarrow ⟶ "
            "uparrow ↑ downarrow ↓ updownarrow ↕ Uparrow ⇑ Downarrow ⇓ nearrow ↗ searrow ↘ "
            "swarrow ↙ nwarrow ↖ hookleftarrow ↩ hookrightarrow ↪ rightharpoonup ⇀ "
            "rightharpoondown ⇁ rightleftharpoons ⇌"
        )
        + _symbols("implies ⟹ impliedby ⟸", "amsmath")
        + _symbols("circlearrowleft ↺ circlearrowright ↻ rightrightarrows ⇉", "amssymb"),
    ),
    (
        mark("Sets and logic"),
        _symbols("forall ∀ exists ∃ neg ¬ top ⊤ bot ⊥ emptyset ∅ aleph ℵ")
        + _symbols(
            "nexists ∄ varnothing ∅ therefore ∴ because ∵ mathbb{N} ℕ mathbb{Z} ℤ mathbb{Q} ℚ "
            "mathbb{R} ℝ mathbb{C} ℂ mathbb{P} ℙ",
            "amssymb",
        ),
    ),
    (
        mark("Delimiters"),
        _symbols(
            "langle ⟨ rangle ⟩ lfloor ⌊ rfloor ⌋ lceil ⌈ rceil ⌉ | ‖ { { } } "
            "lgroup ⟮ rgroup ⟯"
        )
        + _symbols("lvert | rvert | lVert ‖ rVert ‖", "amsmath"),
    ),
    (
        mark("Other symbols"),
        _symbols(
            "infty ∞ partial ∂ nabla ∇ hbar ℏ ell ℓ Re ℜ Im ℑ wp ℘ angle ∠ triangle △ "
            "prime ′ ldots … cdots ⋯ vdots ⋮ ddots ⋱ clubsuit ♣ diamondsuit ♢ heartsuit ♡ "
            "spadesuit ♠ flat ♭ natural ♮ sharp ♯ S § P ¶ copyright © pounds £"
        )
        + _symbols("square □ blacksquare ■ checkmark ✓ lozenge ◊ complement ∁", "amssymb"),
    ),
)

UNICODE_BY_COMMAND = {
    symbol.command: symbol.character for _, symbols in CATEGORIES for symbol in symbols
}
