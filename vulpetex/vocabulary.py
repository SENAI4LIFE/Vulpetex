"""The LaTeX commands, environments, packages and classes offered by the completion list.

``_COMMANDS`` is written the way the command is typed: each ``{name}`` or ``[name]`` becomes a
place to fill in, whose text is a hint. A command that already has places, in the notation of
``snippets``, is used as it is. A line that starts with ``@`` gives the package that the following
commands need. The order matters: among equal matches, the first one is offered first.

``PROVIDERS`` gives, for a package, the classes and packages that make its commands available.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .i18n import mark
from .snippets import visible

_COMMANDS = r"""
@
documentclass[options]{class}
usepackage{package}
usepackage[options]{package}
begin{environment}
part{title}
chapter{title}
section{title}
subsection{title}
subsubsection{title}
paragraph{title}
subparagraph{title}
chapter*{title}
section*{title}
subsection*{title}
subsubsection*{title}
label{key}
ref{label}
pageref{label}
cite{key}
cite[page]{key}
nocite{key}
textbf{text}
textit{text}
emph{text}
underline{text}
texttt{text}
textsc{text}
textrm{text}
textsf{text}
textsl{text}
textmd{text}
textup{text}
textnormal{text}
textsuperscript{text}
textsubscript{text}
footnote{text}
footnotemark
footnotetext{text}
item
item[label]
caption{text}
caption[short]{text}
centering
raggedright
raggedleft
input{file}
include{file}
includeonly{files}
title{title}
author{name}
date{date}
thanks{text}
maketitle
today
tableofcontents
listoffigures
listoftables
appendix
abstractname
bibliography{file}
bibliographystyle{style}
bibitem{key}
newcommand{name}[arguments]{definition}
renewcommand{name}[arguments]{definition}
providecommand{name}{definition}
newenvironment{name}{begin}{end}
renewenvironment{name}{begin}{end}
newtheorem{name}{title}
newtheorem{name}{title}[counter]
newcounter{name}
setcounter{name}{value}
addtocounter{name}{value}
stepcounter{name}
refstepcounter{name}
arabic{counter}
roman{counter}
Roman{counter}
alph{counter}
Alph{counter}
value{counter}
newlength{name}
setlength{name}{length}
addtolength{name}{length}
settowidth{name}{text}
hspace{length}
vspace{length}
hspace*{length}
vspace*{length}
hfill
vfill
hrulefill
dotfill
smallskip
medskip
bigskip
noindent
indent
newline
linebreak
nolinebreak
newpage
clearpage
cleardoublepage
pagebreak
nopagebreak
pagestyle{style}
thispagestyle{style}
pagenumbering{style}
markboth{left}{right}
markright{right}
hline
cline{columns}
multicolumn{columns}{alignment}{text}
parbox{width}{text}
mbox{text}
makebox[width][position]{text}
fbox{text}
framebox[width][position]{text}
raisebox{height}{text}
rule{width}{height}
tiny
scriptsize
footnotesize
small
normalsize
large
Large
LARGE
huge
Huge
bfseries
itshape
ttfamily
sffamily
rmfamily
scshape
mdseries
upshape
slshape
normalfont
linewidth
textwidth
textheight
columnwidth
paperwidth
paperheight
baselineskip
parindent
parskip
baselinestretch
tabcolsep
arraystretch
verb|‹1›|
LaTeX
TeX
LaTeXe
ldots
dots
textbackslash
textasciitilde
textasciicircum
textbar
textless
textgreater
textquoteleft
textquoteright
textquotedblleft
textquotedblright
textendash
textemdash
textbullet
textdegree
textregistered
texttrademark
copyright
pounds
index{entry}
makeindex
marginpar{text}
protect
phantom{text}
hphantom{text}
vphantom{text}
twocolumn
onecolumn
sloppy
fussy
the
makeatletter
makeatother
typeout{message}
AtBeginDocument{code}
AtEndDocument{code}
addcontentsline{list}{unit}{title}
addtocontents{list}{text}
listfiles
selectfont
fontsize{size}{baseline}
fontfamily{family}
frontmatter
mainmatter
backmatter
glossary{entry}
nonumber
frac{numerator}{denominator}
sqrt{x}
sqrt[n]{x}
sum_{lower}^{upper}
prod_{lower}^{upper}
int_{lower}^{upper}
lim_{‹1:x \to 0›}
left( ‹1› \right)
left[ ‹1› \right]
left\{ ‹1› \right\}
left| ‹1› \right|
mathrm{text}
mathbf{text}
mathit{text}
mathsf{text}
mathtt{text}
mathcal{text}
overline{x}
hat{x}
bar{x}
vec{x}
dot{x}
ddot{x}
tilde{x}
widehat{x}
widetilde{x}
overbrace{x}^{text}
underbrace{x}_{text}
stackrel{above}{relation}
displaystyle
textstyle
scriptstyle
big
Big
bigg
Bigg
quad
qquad
limits
nolimits
sin
cos
tan
cot
sec
csc
arcsin
arccos
arctan
sinh
cosh
tanh
log
ln
exp
lim
limsup
liminf
max
min
sup
inf
det
dim
ker
deg
gcd
arg
hom
Pr
bmod
pmod{n}
@amsmath
eqref{label}
text{text}
dfrac{numerator}{denominator}
tfrac{numerator}{denominator}
binom{n}{k}
dbinom{n}{k}
tbinom{n}{k}
cfrac{numerator}{denominator}
intertext{text}
tag{number}
notag
boldsymbol{x}
overset{above}{x}
underset{below}{x}
operatorname{name}
DeclareMathOperator{command}{name}
substack{lines}
numberwithin{counter}{unit}
allowdisplaybreaks
xrightarrow{above}
xleftarrow{above}
iint
iiint
oint
dotsc
dotsb
overleftrightarrow{x}
overrightarrow{x}
overleftarrow{x}
@amssymb
mathbb{R}
mathfrak{text}
@amsthm
theoremstyle{style}
newtheorem*{name}{title}
qedhere
qedsymbol
@bm
bm{x}
@mathtools
coloneqq
prescript{above}{below}{x}
mathclap{x}
DeclarePairedDelimiter{command}{left}{right}
@graphicx
includegraphics[width=‹1:0.8\linewidth›]{‹2›}
includegraphics{file}
graphicspath{{folder/}}
scalebox{factor}{text}
resizebox{width}{height}{text}
reflectbox{text}
rotatebox{angle}{text}
@hyperref
href{url}{text}
url{url}
autoref{label}
nameref{label}
hyperref[label]{text}
hypersetup{options}
texorpdfstring{TeX}{text}
phantomsection
pdfbookmark[level]{title}{name}
@cleveref
cref{label}
Cref{label}
crefrange{first}{last}
crefname{type}{singular}{plural}
labelcref{label}
cpageref{label}
@natbib
citet{key}
citep{key}
citep[before][after]{key}
citeauthor{key}
citeyear{key}
citealt{key}
citealp{key}
setcitestyle{options}
@biblatex
addbibresource{file.bib}
printbibliography
printbibliography[title={title}]
parencite{key}
parencite[page]{key}
textcite{key}
autocite{key}
footcite{key}
fullcite{key}
citetitle{key}
@abntex2cite
citeonline{key}
citeonline[page]{key}
citeauthoronline{key}
citeyear{key}
apud{first}{second}
apudonline{first}{second}
@abntex2
titulo{title}
autor{name}
orientador{name}
coorientador{name}
instituicao{name}
local{city}
data{date}
tipotrabalho{type}
preambulo{text}
imprimircapa
imprimirfolhaderosto
pretextual
textual
postextual
legend{text}
apendices
anexos
partapendices
partanexos
@booktabs
toprule
midrule
bottomrule
cmidrule(lr){columns}
addlinespace
@multirow
multirow{rows}{*}{text}
@array
newcolumntype{letter}[arguments]{definition}
arraybackslash
extrarowheight
@longtable
endfirsthead
endhead
endfoot
endlastfoot
@xcolor
textcolor{color}{text}
color{color}
colorbox{color}{text}
fcolorbox{frame}{background}{text}
definecolor{name}{model}{values}
pagecolor{color}
@colortbl
rowcolor{color}
cellcolor{color}
columncolor{color}
arrayrulecolor{color}
@siunitx
SI{number}{unit}
si{unit}
qty{number}{unit}
unit{unit}
num{number}
ang{angle}
sisetup{options}
numrange{first}{last}
qtyrange{first}{last}{unit}
@listings
lstinline|‹1›|
lstinputlisting[language=Python]{file}
lstset{options}
lstdefinestyle{name}{options}
lstlistoflistings
@minted
mint{‹1›}|‹2›|
inputminted{language}{file}
mintinline{language}{code}
usemintedstyle{style}
@tikz
usetikzlibrary{library}
tikz{code}
tikzset{options}
draw[options] (0,0) -- (1,1);
node[options] (name) at (0,0) {text};
path[options] (0,0);
fill[options] (0,0) circle (1);
coordinate (name) at (0,0);
foreach \x in {1,...,5}
@pgfplots
addplot[options]{expression};
addplot table{file};
addlegendentry{text}
pgfplotsset{compat=1.18}
@beamer
frametitle{title}
framesubtitle{title}
usetheme{theme}
usecolortheme{theme}
usefonttheme{theme}
setbeamertemplate{element}{definition}
setbeamercolor{element}{options}
setbeamerfont{element}{options}
titlepage
pause
only<1>{text}
onslide<1>{text}
uncover<1>{text}
visible<1>{text}
alert{text}
alert<1>{text}
institute{name}
subtitle{title}
insertframenumber
inserttotalframenumber
hyperlink{target}{text}
note{text}
@exam
question[points]
part[points]
subpart[points]
choice
CorrectChoice
printanswers
gradetable
numpoints
fillwithlines{length}
fillin[answer]
@fancyhdr
fancyhf{}
fancyhead[position]{text}
fancyfoot[position]{text}
fancypagestyle{name}{definition}
lhead{text}
chead{text}
rhead{text}
lfoot{text}
cfoot{text}
rfoot{text}
headrulewidth
footrulewidth
@titlesec
titleformat{command}[shape]{format}{label}{separation}{before}
titlespacing{command}{left}{before}{after}
@geometry
geometry{options}
newgeometry{options}
restoregeometry
@setspace
onehalfspacing
doublespacing
singlespacing
setstretch{factor}
@enumitem
setlist{options}
setlist[level]{options}
newlist{name}{type}{depth}
@babel
selectlanguage{language}
foreignlanguage{language}{text}
@fontspec
setmainfont{font}
setsansfont{font}
setmonofont{font}
newfontfamily{command}{font}
@csquotes
enquote{text}
textquote{text}
blockquote{text}
@caption
captionsetup{options}
captionof{type}{text}
@subcaption
subcaptionbox{caption}{content}
subref{label}
@float
floatstyle{style}
restylefloat{type}
newfloat{type}{placement}{list}
@placeins
FloatBarrier
@pdfpages
includepdf[pages=-]{file}
@todonotes
todo{text}
todo[inline]{text}
listoftodos
missingfigure{text}
@glossaries
gls{term}
glspl{term}
Gls{term}
acrshort{term}
acrlong{term}
acrfull{term}
newglossaryentry{term}{name={name}, description={description}}
newacronym{term}{short}{long}
makeglossaries
printglossaries
@imakeidx
printindex
@nomencl
nomenclature{symbol}{description}
makenomenclature
printnomenclature
@algorithm2e
KwData{text}
KwResult{text}
KwIn{text}
KwOut{text}
If{condition}{block}
eIf{condition}{then}{else}
For{condition}{block}
While{condition}{block}
Return{value}
@algpseudocode
State
Require
Ensure
If{condition}
ElsIf{condition}
Else
EndIf
For{condition}
EndFor
While{condition}
EndWhile
Function{name}{arguments}
EndFunction
Procedure{name}{arguments}
EndProcedure
Return
Comment{text}
@subfiles
subfile{file}
@import
import{folder}{file}
subimport{folder}{file}
@microtype
microtypesetup{options}
@multicol
columnbreak
columnseprule
@tcolorbox
newtcolorbox{name}{options}
tcbox{text}
tcbset{options}
@ulem
uline{text}
sout{text}
uwave{text}
@soul
hl{text}
so{text}
st{text}
@mhchem
ce{formula}
@physics
dv{f}{x}
pdv{f}{x}
qty{x}
abs{x}
norm{x}
bra{x}
ket{x}
@lipsum
lipsum[1-3]
"""

_TABLE = "\n\t\\begin{tabular}{‹1:lll›}\n\t\t‹2› & ‹3› & ‹4› \\\\\n\t\\end{tabular}"
_FIGURE = (
    "\\begin{figure}[‹1:htbp›]\n\t\\centering\n"
    "\t\\includegraphics[width=‹2:0.8\\linewidth›]{‹3›}\n"
    "\t\\caption{‹4›}\n\t\\label{fig:‹5›}\n\\end{figure}‹0›"
)
_ENVIRONMENTS: tuple[tuple[str, str, str], ...] = (
    ("document", "", ""),
    ("itemize", "", "\\begin{itemize}\n\t\\item ‹1›\n\\end{itemize}‹0›"),
    ("enumerate", "", "\\begin{enumerate}\n\t\\item ‹1›\n\\end{enumerate}‹0›"),
    ("description", "", "\\begin{description}\n\t\\item[‹1›] ‹2›\n\\end{description}‹0›"),
    ("figure", "graphicx", _FIGURE),
    ("figure*", "graphicx", _FIGURE.replace("{figure}", "{figure*}")),
    (
        "table",
        "",
        "\\begin{table}[htbp]\n\t\\centering\n\t\\caption{‹5›}\n\t\\label{tab:‹6›}"
        + _TABLE
        + "\n\\end{table}‹0›",
    ),
    (
        "table*",
        "",
        "\\begin{table*}[htbp]\n\t\\centering\n\t\\caption{‹5›}\n\t\\label{tab:‹6›}"
        + _TABLE
        + "\n\\end{table*}‹0›",
    ),
    ("tabular", "", "\\begin{tabular}{‹1:lll›}\n\t‹2› & ‹3› & ‹4› \\\\\n\\end{tabular}‹0›"),
    ("equation", "", "\\begin{equation}\n\t\\label{eq:‹1›}\n\t‹2›\n\\end{equation}‹0›"),
    ("equation*", "amsmath", ""),
    ("align", "amsmath", "\\begin{align}\n\t‹1› &= ‹2› \\\\\n\t‹3› &= ‹4›\n\\end{align}‹0›"),
    ("align*", "amsmath", "\\begin{align*}\n\t‹1› &= ‹2› \\\\\n\t‹3› &= ‹4›\n\\end{align*}‹0›"),
    ("aligned", "amsmath", ""),
    ("alignat", "amsmath", "\\begin{alignat}{‹1:2›}\n\t‹2›\n\\end{alignat}‹0›"),
    ("gather", "amsmath", ""),
    ("gather*", "amsmath", ""),
    ("multline", "amsmath", ""),
    ("split", "amsmath", ""),
    ("cases", "amsmath", "\\begin{cases}\n\t‹1› & ‹2› \\\\\n\t‹3› & ‹4›\n\\end{cases}‹0›"),
    ("matrix", "amsmath", ""),
    ("pmatrix", "amsmath", "\\begin{pmatrix}\n\t‹1› & ‹2› \\\\\n\t‹3› & ‹4›\n\\end{pmatrix}‹0›"),
    ("bmatrix", "amsmath", "\\begin{bmatrix}\n\t‹1› & ‹2› \\\\\n\t‹3› & ‹4›\n\\end{bmatrix}‹0›"),
    ("vmatrix", "amsmath", "\\begin{vmatrix}\n\t‹1› & ‹2› \\\\\n\t‹3› & ‹4›\n\\end{vmatrix}‹0›"),
    ("array", "", "\\begin{array}{‹1:cc›}\n\t‹2› & ‹3›\n\\end{array}‹0›"),
    ("math", "", ""),
    ("displaymath", "", ""),
    ("proof", "amsthm", ""),
    ("abstract", "", ""),
    ("center", "", ""),
    ("flushleft", "", ""),
    ("flushright", "", ""),
    ("quote", "", ""),
    ("quotation", "", ""),
    ("verse", "", ""),
    ("verbatim", "", ""),
    ("minipage", "", "\\begin{minipage}{‹1:0.48\\textwidth›}\n\t‹2›\n\\end{minipage}‹0›"),
    ("titlepage", "", ""),
    ("multicols", "multicol", "\\begin{multicols}{‹1:2›}\n\t‹2›\n\\end{multicols}‹0›"),
    ("longtable", "longtable", "\\begin{longtable}{‹1:lll›}\n\t‹2›\n\\end{longtable}‹0›"),
    (
        "tabularx",
        "tabularx",
        "\\begin{tabularx}{‹1:\\textwidth›}{‹2:lXX›}\n\t‹3›\n\\end{tabularx}‹0›",
    ),
    (
        "subfigure",
        "subcaption",
        "\\begin{subfigure}{‹1:0.48\\textwidth›}\n\t\\centering\n"
        "\t\\includegraphics[width=\\linewidth]{‹2›}\n"
        "\t\\caption{‹3›}\n\t\\label{fig:‹4›}\n\\end{subfigure}‹0›",
    ),
    (
        "wrapfigure",
        "wrapfig",
        "\\begin{wrapfigure}{‹1:r›}{‹2:0.4\\textwidth›}\n\t\\centering\n"
        "\t\\includegraphics[width=\\linewidth]{‹3›}\n"
        "\t\\caption{‹4›}\n\t\\label{fig:‹5›}\n\\end{wrapfigure}‹0›",
    ),
    (
        "lstlisting",
        "listings",
        "\\begin{lstlisting}[language=‹1:Python›, caption={‹2›}, label={lst:‹3›}]\n"
        "‹4›\n\\end{lstlisting}‹0›",
    ),
    ("minted", "minted", "\\begin{minted}{‹1:python›}\n‹2›\n\\end{minted}‹0›"),
    ("tikzpicture", "tikz", ""),
    ("axis", "pgfplots", "\\begin{axis}[xlabel={‹1›}, ylabel={‹2›}]\n\t‹3›\n\\end{axis}‹0›"),
    ("frame", "beamer", "\\begin{frame}{‹1›}\n\t‹2›\n\\end{frame}‹0›"),
    ("block", "beamer", "\\begin{block}{‹1›}\n\t‹2›\n\\end{block}‹0›"),
    (
        "columns",
        "beamer",
        "\\begin{columns}\n\t\\begin{column}{0.48\\textwidth}\n\t\t‹1›\n\t\\end{column}\n"
        "\t\\begin{column}{0.48\\textwidth}\n\t\t‹2›\n\t\\end{column}\n\\end{columns}‹0›",
    ),
    ("questions", "exam", "\\begin{questions}\n\t\\question ‹1›\n\\end{questions}‹0›"),
    ("choices", "exam", "\\begin{choices}\n\t\\choice ‹1›\n\\end{choices}‹0›"),
    ("solution", "exam", ""),
    ("citacao", "abntex2", ""),
    ("resumo", "abntex2", ""),
    ("alineas", "abntex2", "\\begin{alineas}\n\t\\item ‹1›\n\\end{alineas}‹0›"),
    ("siglas", "abntex2", "\\begin{siglas}\n\t\\item[‹1›] ‹2›\n\\end{siglas}‹0›"),
    ("simbolos", "abntex2", "\\begin{simbolos}\n\t\\item[‹1›] ‹2›\n\\end{simbolos}‹0›"),
    ("algorithm", "algorithm2e", "\\begin{algorithm}\n\t\\caption{‹1›}\n\t‹2›\n\\end{algorithm}‹0›"),
    ("algorithmic", "algpseudocode", "\\begin{algorithmic}[1]\n\t\\State ‹1›\n\\end{algorithmic}‹0›"),
    ("tcolorbox", "tcolorbox", "\\begin{tcolorbox}[title={‹1›}]\n\t‹2›\n\\end{tcolorbox}‹0›"),
    ("sidewaysfigure", "rotating", ""),
    ("sidewaystable", "rotating", ""),
    ("landscape", "pdflscape", ""),
    ("appendices", "appendix", ""),
    ("comment", "comment", ""),
    ("thebibliography", "", "\\begin{thebibliography}{99}\n\t\\bibitem{‹1›} ‹2›\n\\end{thebibliography}‹0›"),
)

PACKAGES: tuple[tuple[str, str], ...] = (
    ("amsmath", mark("Equations, matrices and alignment")),
    ("amssymb", mark("More mathematical symbols")),
    ("amsthm", mark("Theorems and proofs")),
    ("mathtools", mark("Additions to amsmath")),
    ("bm", mark("Bold mathematical symbols")),
    ("graphicx", mark("Images")),
    ("hyperref", mark("Links in the PDF")),
    ("babel", mark("Language of the document")),
    ("fontenc", mark("Font encoding; use the option T1")),
    ("inputenc", mark("File encoding; UTF-8 is already the default")),
    ("lmodern", mark("Latin Modern fonts")),
    ("microtype", mark("Finer spacing and fewer bad line breaks")),
    ("geometry", mark("Margins and paper size")),
    ("booktabs", mark("Tables with professional rules")),
    ("array", mark("More column types for tables")),
    ("tabularx", mark("Tables with a fixed width")),
    ("longtable", mark("Tables that span pages")),
    ("multirow", mark("Cells that span rows")),
    ("multicol", mark("Text in columns")),
    ("xcolor", mark("Colors")),
    ("colortbl", mark("Colors in tables")),
    ("siunitx", mark("Numbers and units")),
    ("cleveref", mark("References that include the type")),
    ("biblatex", mark("Bibliography processed by Biber")),
    ("natbib", mark("Author and year citations")),
    ("abntex2cite", mark("Citations in the ABNT standard")),
    ("csquotes", mark("Quotation marks of each language")),
    ("listings", mark("Source code")),
    ("minted", mark("Source code colored by Pygments")),
    ("tikz", mark("Drawings")),
    ("pgfplots", mark("Charts")),
    ("caption", mark("Format of captions")),
    ("subcaption", mark("Figures side by side")),
    ("float", mark("Figures in a fixed place")),
    ("placeins", mark("Barriers for floating figures")),
    ("wrapfig", mark("Text around figures")),
    ("rotating", mark("Rotated figures and tables")),
    ("pdflscape", mark("Pages in landscape")),
    ("pdfpages", mark("Pages of another PDF")),
    ("enumitem", mark("Format of lists")),
    ("fancyhdr", mark("Headers and footers")),
    ("titlesec", mark("Format of headings")),
    ("setspace", mark("Line spacing")),
    ("indentfirst", mark("Indentation of the first paragraph")),
    ("parskip", mark("Space between paragraphs")),
    ("fontspec", mark("System fonts, with XeLaTeX or LuaLaTeX")),
    ("unicode-math", mark("OpenType mathematical fonts")),
    ("glossaries", mark("Glossaries and acronyms")),
    ("nomencl", mark("List of symbols")),
    ("imakeidx", mark("Index")),
    ("algorithm2e", mark("Algorithms")),
    ("algpseudocode", mark("Algorithms in pseudocode")),
    ("todonotes", mark("Notes and pending tasks")),
    ("tcolorbox", mark("Colored boxes")),
    ("url", mark("Web addresses")),
    ("verbatim", mark("Text without formatting and comments")),
    ("comment", mark("Blocks that are not compiled")),
    ("fancyvrb", mark("Text without formatting, with options")),
    ("ulem", mark("Underlined and struck text")),
    ("soul", mark("Highlighted text")),
    ("mhchem", mark("Chemical formulas")),
    ("circuitikz", mark("Electrical circuits")),
    ("physics", mark("Notation for physics")),
    ("appendix", mark("Appendices")),
    ("subfiles", mark("Files that compile alone")),
    ("import", mark("Files from other folders")),
    ("lipsum", mark("Filler text")),
    ("times", mark("Times fonts")),
    ("newtxtext", mark("Times fonts for text")),
    ("newtxmath", mark("Times fonts for mathematics")),
    ("helvet", mark("Helvetica font")),
    ("etoolbox", mark("Programming tools")),
    ("lineno", mark("Line numbers")),
    ("epstopdf", mark("Conversion of EPS images")),
)

CLASSES: tuple[tuple[str, str], ...] = (
    ("article", mark("Article")),
    ("report", mark("Report")),
    ("book", mark("Book")),
    ("letter", mark("Letter")),
    ("beamer", mark("Presentation")),
    ("abntex2", mark("Academic work (ABNT)")),
    ("exam", mark("Exercises or exam")),
    ("memoir", mark("Books, with many options")),
    ("scrartcl", mark("Article, KOMA-Script")),
    ("scrreprt", mark("Report, KOMA-Script")),
    ("scrbook", mark("Book, KOMA-Script")),
    ("IEEEtran", mark("Papers for the IEEE")),
    ("elsarticle", mark("Papers for Elsevier")),
    ("llncs", mark("Papers for Springer")),
    ("acmart", mark("Papers for the ACM")),
    ("revtex4-2", mark("Papers for the APS")),
    ("amsart", mark("Papers for the AMS")),
    ("standalone", mark("One figure per file")),
    ("subfiles", mark("Files that compile alone")),
    ("moderncv", mark("Curriculum vitae")),
)

PROVIDERS = {
    "amsmath": {"acmart", "amsart", "beamer", "mathtools", "unicode-math"},
    "amssymb": {"beamer", "unicode-math"},
    "amsthm": {"acmart", "amsart", "beamer"},
    "appendix": {"abntex2", "memoir"},
    "array": {"abntex2", "memoir", "siunitx", "tabularx"},
    "booktabs": {"abntex2", "acmart", "memoir"},
    "caption": {"acmart", "subcaption"},
    "enumitem": {"abntex2"},
    "fancyhdr": {"acmart"},
    "float": {"acmart", "floatrow"},
    "geometry": {"acmart", "beamer"},
    "graphicx": {
        "acmart", "beamer", "elsarticle", "mathtools", "pdfpages", "pgfplots", "svg",
        "tcolorbox", "tikz", "todonotes",
    },
    "hyperref": {"abntex2", "acmart", "beamer"},
    "imakeidx": {"abntex2", "makeidx", "memoir"},
    "microtype": {"acmart"},
    "natbib": {"acmart", "elsarticle"},
    "pdflscape": {"pdfpages"},
    "setspace": {"abntex2", "abntex2cite", "acmart", "memoir"},
    "tabularx": {"abntex2", "memoir"},
    "tikz": {"pgfplots", "todonotes"},
    "xcolor": {
        "acmart", "beamer", "pdfpages", "pgfplots", "svg", "tcolorbox", "tikz", "todonotes",
    },
}  # fmt: skip
BIBLIOGRAPHY_STYLES = (
    "plain", "unsrt", "abbrv", "alpha", "apalike", "plainnat", "abbrvnat", "unsrtnat",
    "ieeetr", "IEEEtran", "acm", "siam", "abntex2-alf", "abntex2-num",
)  # fmt: skip
PAGE_STYLES = ("plain", "empty", "headings", "myheadings", "fancy")
NUMBERINGS = ("arabic", "roman", "Roman", "alph", "Alph")

_HINT = re.compile(r"(?<=[{\[])([\w ./=,-]+?)(?=[}\]])")
_NAME = re.compile(r"[A-Za-z@]+\*?")


@dataclass(frozen=True)
class Command:
    """``shape`` is how the command is written and ``snippet`` what is inserted."""

    name: str
    shape: str
    snippet: str
    package: str


@dataclass(frozen=True)
class Environment:
    name: str
    package: str
    snippet: str


def _command(shape: str, package: str) -> Command:
    """Build a command from its shape; words with a meaning of their own stay as defaults."""
    name = _NAME.match(shape)
    if "‹" in shape or not name:
        return Command(name[0] if name else shape, "\\" + visible(shape), "\\" + shape, package)
    count = 0

    def place(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        hint = match[1]
        keeps = "=" in hint or hint in ("R", "*") or hint[0].isdigit() or hint.startswith("pages")
        return f"‹{count}:{hint}›" if keeps else f"‹{count}›"

    return Command(name[0], "\\" + shape, "\\" + _HINT.sub(place, shape), package)


def _read_commands() -> tuple[Command, ...]:
    package = ""
    found = []
    for line in _COMMANDS.strip().splitlines():
        if line.startswith("@"):
            package = line[1:]
        else:
            found.append(_command(line, package))
    return tuple(found)


def environment_snippet(name: str) -> str:
    """Return the text that opens and closes an environment without a snippet of its own."""
    return f"\\begin{{{name}}}\n\t‹1›\n\\end{{{name}}}‹0›"


COMMANDS = _read_commands()
ENVIRONMENTS = tuple(
    Environment(name, package, snippet or environment_snippet(name))
    for name, package, snippet in _ENVIRONMENTS
)
