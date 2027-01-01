#!/usr/bin/env python3
"""Parse official GATE ECE question and final answer key PDFs into structured JSON.

Extracts answer keys first (locked source of truth), segments bordered question tables,
crops crisp 200 DPI PNG diagrams or full question-card fallbacks via PyMuPDF, runs a
conservative keyword pre-tagger strictly constrained to taxonomy/gate2027-ec.json, and
writes low-confidence/unverified items to review-needed.txt.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pdfplumber
import pymupdf
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
TAXONOMY_PATH = ROOT / "taxonomy" / "gate2027-ec.json"
MANIFEST_PATH = ROOT / "sources" / "official-manifests.json"
DEFAULT_FIGURES_ROOT = ROOT / "assets" / "figures"
DEFAULT_PAPERS_ROOT = ROOT / "data" / "papers"
DEFAULT_REVIEW_LOG = ROOT / "review-needed.txt"

VALID_CHOICES = {"A", "B", "C", "D"}
Q_START_RE = re.compile(r"^\s*Q\.?\s*(\d+)\s*$", re.IGNORECASE)
OPT_LABEL_RE = re.compile(r"^\s*\(\s*([A-D])\s*\)\s*$")
NUM_TOKEN = r"[+-]?\d+(?:\.\d+)?"
NAT_RANGE_RE = re.compile(
    rf"^\s*({NUM_TOKEN})\s*(?:to|TO|–|—|\s-\s)\s*({NUM_TOKEN})\s*$"
)
NAT_SINGLE_RE = re.compile(rf"^\s*({NUM_TOKEN})\s*$")
OR_SPLIT_RE = re.compile(r"\s+\bOR\b\s+", re.IGNORECASE)
KEY_LINE_FALLBACK_RE = re.compile(
    r"^\s*(\d+)\s+\d+\s+(MCQ|MSQ|NAT)\s+(GA|EC)\s+(.+?)\s+([12])(?:\s+\S+)?\s*$",
    re.IGNORECASE,
)

# Unicode indicators of 2D math layout where plain text extraction loses structure
HEAVY_MATH_CHARS = set("∑∫∏∬∭∮√∛∜⁄⎡⎢⎣⎤⎥⎦⎧⎨⎩⎫⎬⎭‖")
MATH_FONT_HINTS = ("cambriamath", "cmmi", "cmsy", "cmex", "stix", "euclid", "mtex", "symbol")

UNIT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bin\s+(kΩ\.?m|kΩ\.?m)\b"), "kΩ·m"),
    (re.compile(r"\bin\s+(MHz|kHz|GHz|Hz)\b"), ""),
    (re.compile(r"\bin\s+(mW|µW|μW|uW|kW|W)\b"), ""),
    (re.compile(r"\bin\s+(ms|µs|μs|us|ns|ps|s)\b"), ""),
    (re.compile(r"\bin\s+(seconds?)\b", re.IGNORECASE), "s"),
    (re.compile(r"\bin\s+(mV|µV|μV|uV|kV|V)\b"), ""),
    (re.compile(r"\bin\s+(Volts?)\b", re.IGNORECASE), "V"),
    (re.compile(r"\bin\s+(mA|µA|μA|uA|A)\b"), ""),
    (re.compile(r"\bin\s+(Amperes?)\b", re.IGNORECASE), "A"),
    (re.compile(r"\bin\s+(MΩ|kΩ|Ω|MΩ|kΩ|Ω)\b"), ""),
    (re.compile(r"\bin\s+(ohms?)\b", re.IGNORECASE), "Ω"),
    (re.compile(r"\bin\s+(dB|dBm|dBW)\b"), ""),
    (re.compile(r"\bin\s+(rad/s|bits/s|bps|kbps|Mbps|bits/sample|bits)\b"), ""),
    (re.compile(r"\bin\s+(m/s|km/h|cm|mm|nm|µm|μm|m)\b"), ""),
    (re.compile(r"\bin\s+(pF|nF|µF|μF|uF|mF|F|nH|µH|μH|uH|mH|H)\b"), ""),
    (re.compile(r"\bin\s+(degrees?|radians?)\b", re.IGNORECASE), ""),
    (re.compile(r"\bin\s+(V/V|A/A)\b"), ""),
]

# Conservative keyword rules: (tag, strong_patterns, weak_patterns)
# Every tag is verified against taxonomy/gate2027-ec.json at startup.
TAG_RULES: list[tuple[str, list[str], list[str]]] = [
    # --- General Aptitude (GA) ---
    ("GA.verbal.analogies", [r"\banalogous\b", r"\banalogy\b"], [r"\bintensity\b", r"\bpair of words\b", r"\bgroup-i\b"]),
    ("GA.verbal.reading-comprehension", [r"\bcoherent paragraph\b", r"\bpassage\b", r"\binferred from the\b", r"\bauthor\b"], [r"\bparagraph\b", r"\bsequence\b"]),
    ("GA.verbal.grammar", [r"\bgrammatically\b", r"\btense\b", r"\bcomplete the above sentence\b", r"\bmost appropriate option to complete\b"], [r"\bblank\b", r"\bsentence\b", r"\bpreposition\b", r"\bhad i\b", r"\bcould have\b"]),
    ("GA.verbal.vocabulary", [r"\bsynonym\b", r"\bantonym\b", r"\bmeaning of\b", r"\bclosest in meaning\b", r"\bopposite in meaning\b"], [r"\bword\b", r"\bphrase\b", r"\bmissing word\b"]),
    ("GA.spatial.paper-folding", [r"\bpaper fold\b", r"\bfolded\b", r"\bunfolded\b", r"\bpunched\b"], [r"\bcrease\b", r"\bfold\b"]),
    ("GA.spatial.transformations", [r"\brotated\b", r"\brotation\b", r"\bmirror image\b", r"\breflection\b", r"\bsymmetry\b", r"\b3d view\b", r"\btop view\b", r"\bfront view\b"], [r"\brotate\b", r"\bflip\b"]),
    ("GA.spatial.pattern-completion", [r"\bpattern\b", r"\btile\b", r"\bshaded region\b", r"\bmissing piece\b", r"\bcube\b", r"\bdice\b", r"\bdie\b"], [r"\bgrid\b", r"\bfigure\b"]),
    ("GA.analytical.seating-blood-relations", [r"\bsitting\b", r"\bseated\b", r"\bbrother\b", r"\bsister\b", r"\bfather\b", r"\bmother\b", r"\bgrandfather\b", r"\bround table\b"], [r"\bclockwise\b", r"\bopposite to\b", r"\bwest\b", r"\bnorth\b"]),
    ("GA.analytical.series-coding", [r"\bcoded as\b", r"\bnext term\b", r"\bnumber series\b", r"\bmissing number\b"], [r"\bseries\b", r"\bcoding\b"]),
    ("GA.analytical.logic-deduction", [r"\bstatements?\b.*\bconclusions?\b", r"\bdeduce\b", r"\bmust be true\b", r"\bnecessarily\b", r"\bonly if\b", r"\bif and only if\b", r"\btruth-teller\b", r"\bliar\b"], [r"\bconclusion\b", r"\bstatement\b", r"\bpossible\b"]),
    ("GA.quantitative.data-interpretation", [r"\bbar graph\b", r"\bpie chart\b", r"\bhistogram\b", r"\btable below\b", r"\bchart shows\b"], [r"\bchart\b", r"\bpercentage\b", r"\bgraph\b"]),
    ("GA.quantitative.probability-counting", [r"\bprobability\b", r"\bpermutation\b", r"\bcombination\b", r"\bways to\b", r"\brandomly\b", r"\bfair coin\b", r"\bfair die\b", r"\bdice\b"], [r"\bselect\b", r"\barrange\b"]),
    ("GA.quantitative.geometry", [r"\btriangle\b", r"\bcircle\b", r"\brectangle\b", r"\bsquare\b", r"\bpolygon\b", r"\bperimeter\b", r"\barea of\b", r"\bvolume of\b", r"\bradius\b", r"\bcylinder\b", r"\bcone\b", r"\bsphere\b", r"\bchord\b", r"\btangent\b"], [r"\bangle\b", r"\bsegment\b", r"\blength\b", r"\biterative algorithm\b"]),
    ("GA.quantitative.algebra", [r"\bpolynomial\b", r"\bquadratic\b", r"\blogarithm\b", r"\bplots represents\b", r"\bf\s*\(\s*x\s*\)\b"], [r"\bequation\b", r"\binequality\b", r"\breal number\b", r"\bratio\b"]),
    ("GA.quantitative.arithmetic", [r"\bprofit\b", r"\bdiscount\b", r"\binterest\b", r"\boverhead\b", r"\btax\b", r"\baverage\b", r"\bspeed\b", r"\bdistance\b", r"\bmusical notes?\b", r"\bfrequency of each note\b"], [r"\bpercent\b", r"\b%\b", r"\bratio\b", r"\bfee\b", r"\b₹\b", r"\brs\.?\b", r"\bhz\b"]),

    # --- Engineering Mathematics (EM) ---
    ("EM.linear-algebra.eigenvalues-eigenvectors", [r"\beigenvalue", r"\beigenvector", r"\bcharacteristic polynomial\b", r"\bdiagonaliz", r"\bcayley-hamilton\b"], [r"\btrace\b", r"\bspectral\b"]),
    ("EM.linear-algebra.rank-determinant", [r"\brank of\b", r"\bdeterminant\b", r"\bnullity\b", r"\binvertible\b", r"\bsingular matrix\b"], [r"\bmatrix\b", r"\bdet\s*\("]),
    ("EM.linear-algebra.linear-equations", [r"\bsystem of linear equations\b", r"\bunique solution\b", r"\binfinitely many solutions\b", r"\bno solution\b", r"\bleast squares?\b", r"\beuclidean norm\b"], [r"\blinear\b", r"\bax\s*=\s*b\b", r"\bconsistent\b", r"\bvector\b"]),
    ("EM.linear-algebra.vector-spaces", [r"\bvector space\b", r"\bsubspace\b", r"\bbasis\b", r"\blinearly independent\b", r"\blinearly dependent\b", r"\binner product\b", r"\borthogonal\b", r"\bspan\b", r"\bdimension\b"], [r"\bvectors?\b", r"\bnorm\b"]),
    ("EM.calculus.taylor-series", [r"\btaylor\b", r"\bmaclaurin\b", r"\bpower series\b", r"\bconverges?\b", r"\bconvergence\b", r"\binfinite series\b"], [r"\bseries\b"]),
    ("EM.calculus.mean-value-theorems", [r"\bmean value theorem\b", r"\brolle'?s?\b", r"\bl'?h[oô]pital\b", r"\bcontinuity\b", r"\bdifferentiable\b"], [r"\blimit\b"]),
    ("EM.calculus.maxima-minima", [r"\bmaxima\b", r"\bminima\b", r"\blocal maximum\b", r"\blocal minimum\b", r"\bglobal minimum\b", r"\bglobal maximum\b", r"\bstationary point\b", r"\bsaddle point\b", r"\bcritical point\b"], [r"\bminimize\b", r"\bmaximize\b", r"\bmin\b"]),
    ("EM.calculus.multiple-integrals", [r"\bdouble integral\b", r"\btriple integral\b", r"\bmultiple integral\b", r"\bjacobian\b", r"\bchange of order\b"], [r"\barea enclosed\b", r"\bregion\b"]),
    ("EM.calculus.definite-improper-integrals", [r"\bdefinite integral\b", r"\bimproper integral\b", r"\bintegral\b", r"\b∫"], [r"\bevaluate\b", r"\bconverge\b"]),
    ("EM.ode-pde.euler-cauchy", [r"\beuler-cauchy\b", r"\bcauchy-euler\b"], []),
    ("EM.ode-pde.ivp-bvp", [r"\binitial value problem\b", r"\bboundary value problem\b", r"\bparticular solution\b"], [r"\by\s*\(\s*0\s*\)\b"]),
    ("EM.ode-pde.linear-ode", [r"\bdifferential equation\b", r"\bdy/dx\b", r"\bd\s*2\s*y\b", r"\bgeneral solution\b", r"\bode\b", r"\bwronskian\b"], [r"\bderivative\b"]),
    ("EM.ode-pde.legacy-nonlinear-first-order", [r"\bbernoulli equation\b", r"\bexact differential equation\b", r"\bintegrating factor\b"], []),
    ("EM.vector-calc.gauss-green-stokes", [r"\bdivergence theorem\b", r"\bgauss'?s?\s+theorem\b", r"\bstokes'?\s+theorem\b", r"\bgreen'?s?\s+theorem\b"], [r"\bclosed surface\b", r"\bclosed contour\b"]),
    ("EM.vector-calc.grad-div-curl", [r"\bgradient\b", r"\bdivergence\b", r"\bcurl\b", r"\bdirectional derivative\b", r"\blaplacian\b", r"\bsolenoidal\b", r"\birrotational\b", r"\bscalar field\b", r"\bvector field\b"], [r"\b∇\b"]),
    ("EM.vector-calc.line-surface-volume-integrals", [r"\bline integral\b", r"\bsurface integral\b", r"\bvolume integral\b", r"\bflux integral\b"], [r"\bcontour\b", r"\bpath\b"]),
    ("EM.complex.laurent-residue", [r"\blaurent\b", r"\bresidue\b", r"\bpole of order\b", r"\bessential singularity\b", r"\bremovable singularity\b"], [r"\bcontour integral\b", r"\bsingularity\b"]),
    ("EM.complex.cauchy-integral", [r"\bcauchy'?s?\s+integral\b", r"\bcauchy'?s?\s+theorem\b", r"\b∮"], [r"\bcomplex plane\b", r"\bunit circle\b", r"\bcontour\b"]),
    ("EM.complex.analytic-functions", [r"\banalytic function\b", r"\bcauchy-riemann\b", r"\bharmonic function\b", r"\bholomorphic\b", r"\bconformal\b"], [r"\bcomplex variable\b", r"\bcomplex function\b"]),
    ("EM.probability.bayes-conditional", [r"\bbayes\b", r"\bconditional probability\b", r"\bwithout replacement\b", r"\bwith replacement\b", r"\bmutually exclusive\b", r"\bindependent events?\b"], [r"\bprobability\b", r"\bballs?\b", r"\burn\b", r"\bpot\b", r"\bcoin\b", r"\bcard\b"]),
    ("EM.probability.correlation-regression", [r"\bcorrelation coefficient\b", r"\bcovariance\b", r"\bregression\b", r"\buncorrelated\b"], [r"\bcorrelation\b", r"\bjointly\b"]),
    ("EM.probability.mean-variance", [r"\bexpectation\b", r"\bexpected value\b", r"\bvariance\b", r"\bstandard deviation\b", r"\bmoment generating\b", r"\bfair dice\b", r"\bdice\b"], [r"\bmean\b", r"\be\[x\]\b"]),
    ("EM.probability.random-variables-distributions", [r"\brandom variable", r"\bgaussian\b", r"\bnormal distribution\b", r"\bpoisson\b", r"\bbinomial\b", r"\bexponential distribution\b", r"\buniform distribution\b", r"\bbernoulli\b", r"\bprobability density\b", r"\bprobability mass\b", r"\bpdf\b", r"\bpmf\b", r"\bcdf\b", r"\brayleigh\b"], [r"\bdistribution\b", r"\bfair coin\b"]),

    # --- Networks, Signals and Systems (NS) ---
    ("NS.circuits.thevenin-norton", [r"\bth[eé]venin\b", r"\bnorton\b"], [r"\bequivalent resistance\b", r"\bopen-circuit voltage\b", r"\bshort-circuit current\b"]),
    ("NS.circuits.max-power-transfer", [r"\bmaximum power transfer\b", r"\bmaximum average power\b", r"\bmaximum power\b"], [r"\bpower delivered\b", r"\bload resistance\b"]),
    ("NS.circuits.superposition-reciprocity", [r"\bsuperposition\b", r"\breciprocity\b", r"\btellegen\b", r"\bcompensation theorem\b", r"\bmillman\b"], []),
    ("NS.circuits.phasors-power", [r"\bphasor\b", r"\bpower factor\b", r"\breactive power\b", r"\bapparent power\b", r"\bcomplex power\b", r"\bactive power\b", r"\brms value\b", r"\bseries rlc\b", r"\bparallel rlc\b", r"\bresonant frequency\b", r"\bquality factor\b", r"\bsteady[- ]state\b.*\bsinusoid"], [r"\bsinusoidal\b", r"\bac source\b", r"\baverage power\b"]),
    ("NS.circuits.node-mesh", [r"\bnodal analysis\b", r"\bmesh analysis\b", r"\bkvl\b", r"\bkcl\b", r"\bkirchhoff\b", r"\bdependent source\b", r"\bcurrent source\b", r"\bvoltage source\b", r"\bnetwork shown\b", r"\bcircuit shown\b"], [r"\bresistor", r"\bnode voltage\b", r"\bbranch current\b", r"\bimpedance\b"]),
    ("NS.transients.two-port-networks", [r"\btwo-port\b", r"\bz-parameter", r"\by-parameter", r"\babcd parameter", r"\bh-parameter", r"\bhybrid parameter", r"\badmittance parameter", r"\btransmission parameter", r"\bdriving-point\b"], [r"\bport 1\b", r"\bport 2\b"]),
    ("NS.transients.wye-delta", [r"\bwye-delta\b", r"\bstar-delta\b", r"\bdelta-star\b", r"\bdelta-wye\b"], [r"\bbridge circuit\b", r"\bwheatstone\b"]),
    ("NS.transients.laplace-circuits", [r"\blaplace transform\b", r"\binitial condition\b", r"\bunit step\b.*\bcircuit\b", r"\bs-domain\b", r"\bunilateral laplace\b", r"\bbilateral laplace\b", r"\broc\b", r"\bregion of convergence\b"], [r"\blaplace\b", r"\bh\s*\(\s*s\s*\)\b"]),
    ("NS.transients.rl-rc-rlc", [r"\btime constant\b", r"\btransient\b", r"\bswitch is closed\b", r"\bswitch is opened\b", r"\bat t\s*=\s*0\b", r"\brl circuit\b", r"\brc circuit\b", r"\brlc circuit\b", r"\bcapacitor\b.*\binductor\b", r"\bcharged capacitor\b"], [r"\bswitch\b", r"\bcapacitor\b", r"\binductor\b", r"\bdamped\b"]),
    ("NS.lti.convolution", [r"\bconvolution\b", r"\bconvolved\b", r"\bimpulse response\b", r"\bstep response\b"], [r"\blti\b", r"\bcausal\b"]),
    ("NS.lti.group-phase-delay", [r"\bgroup delay\b", r"\bphase delay\b", r"\blinear phase\b", r"\ball-pass\b"], [r"\bphase response\b"]),
    ("NS.lti.poles-zeros-stability", [r"\bbibo stab", r"\bminimum phase\b", r"\bnon-minimum phase\b", r"\bpole-zero\b", r"\bpoles and zeros\b", r"\blti system\b", r"\bcausal system\b", r"\bsystem is stable\b", r"\btime-invariant\b", r"\bmemoryless\b", r"\binvertible system\b"], [r"\bpoles?\b", r"\bzeros?\b", r"\bcausal\b", r"\bstable\b"]),
    ("NS.ct-signals.fourier-series", [r"\bfourier series\b", r"\btrigonometric fourier\b", r"\bexponential fourier\b", r"\bperiodic signal\b", r"\bparseval\b.*\bperiodic\b", r"\bharmonic"], [r"\bperiodic\b", r"\bfundamental frequency\b"]),
    ("NS.ct-signals.nyquist-sampling-reconstruction", [r"\bnyquist rate\b", r"\bsampling theorem\b", r"\bsampling frequency\b", r"\bsampling interval\b", r"\baliasing\b", r"\breconstruction filter\b", r"\bideal sampler\b", r"\bunder-?sampled\b", r"\bband-?limited\b"], [r"\bsampled at\b", r"\bsampling\b"]),
    ("NS.ct-signals.fourier-transform", [r"\bfourier transform\b", r"\bctft\b", r"\benergy spectral density\b", r"\bparseval\b", r"\bhilbert transform\b", r"\bsinc\b", r"\bdirac\b", r"\bimpulse train\b", r"\bfrequency response\b", r"\bcut-?off frequency\b", r"\bbandwidth\b"], [r"\bspectrum\b", r"\bfrequency domain\b", r"\bx\s*\(\s*j\s*ω\s*\)\b", r"\bx\s*\(\s*f\s*\)\b"]),
    ("NS.dt-signals.fir-iir-design", [r"\bfir filter\b", r"\biir filter\b", r"\bbilinear transform\b", r"\bimpulse invariance\b", r"\bwindow method\b", r"\bhamming\b", r"\bhanning\b"], [r"\bfir\b", r"\biir\b", r"\bdigital filter\b"]),
    ("NS.dt-signals.dft", [r"\bdft\b", r"\bdiscrete fourier transform\b", r"\bfft\b", r"\bcircular convolution\b", r"\bidft\b", r"\bbutterfly\b", r"\btwiddle factor\b"], []),
    ("NS.dt-signals.dtft", [r"\bdtft\b", r"\bdiscrete-time fourier\b", r"\bperiodic in 2\b"], [r"\bx\s*\(\s*e\^"],),
    ("NS.dt-signals.z-transform", [r"\bz-transform\b", r"\binverse z-transform\b", r"\bdifference equation\b", r"\bh\s*\(\s*z\s*\)\b", r"\bx\s*\(\s*z\s*\)\b", r"\bdiscrete-time lti\b", r"\bdiscrete-time signal\b", r"\bdiscrete-time system\b"], [r"\bunit circle\b", r"\bx\[n\]\b", r"\by\[n\]\b", r"\bh\[n\]\b", r"\bδ\[n\]\b"]),
    ("NS.dt-signals.legacy-dt-processing-of-ct", [r"\bdiscrete-time processing of continuous\b", r"\bc/d\b.*\bd/c\b"], []),

    # --- Electronic Devices (ED) ---
    ("ED.bands.band-formation", [r"\benergy band formation\b", r"\bkronig-penney\b", r"\bforbidden gap\b", r"\bband diagram\b", r"\bconduction band\b.*\bvalence band\b"], [r"\benergy band\b", r"\bbandgap\b"]),
    ("ED.bands.direct-indirect-bandgap", [r"\bdirect bandgap\b", r"\bindirect bandgap\b", r"\be-k diagram\b", r"\bdirect band gap\b", r"\bindirect band gap\b", r"\beffective mass\b"], []),
    ("ED.bands.carrier-concentration", [r"\bcarrier concentration\b", r"\bfermi level\b", r"\bfermi energy\b", r"\bfermi-dirac\b", r"\bboltzmann approximation\b", r"\bmass action law\b", r"\beffective density of states\b", r"\bdoping concentration\b", r"\bn_i\b"], [r"\bdonor\b", r"\bacceptor\b", r"\bfermi\b", r"\bdoped\b"]),
    ("ED.bands.intrinsic-extrinsic", [r"\bintrinsic semiconductor\b", r"\bextrinsic semiconductor\b", r"\bn-type\b", r"\bp-type\b", r"\bdegenerate semiconductor\b"], [r"\bsemiconductor\b", r"\bsilicon\b", r"\bgermanium\b", r"\bgaas\b"]),
    ("ED.transport.drift-diffusion", [r"\bdrift current\b", r"\bdiffusion current\b", r"\beinstein relation\b", r"\bdiffusion length\b", r"\bdiffusion coefficient\b", r"\bhall effect\b", r"\bhall voltage\b"], [r"\bdrift\b", r"\bdiffusion\b"]),
    ("ED.transport.mobility-resistivity", [r"\belectron and hole mobilities\b", r"\bintrinsic resistivity\b", r"\bconductivity of a semiconductor\b", r"\bdrift velocity\b", r"\bmobility\b", r"\bsheet resistance\b"], [r"\bresistivity\b", r"\bconductivity\b"]),
    ("ED.transport.generation-recombination", [r"\bcarrier lifetime\b", r"\brecombination\b", r"\bexcess carrier\b", r"\bminority carrier\b", r"\boptical generation\b", r"\bsrh\b", r"\bshockley-read-hall\b"], []),
    ("ED.transport.poisson-continuity", [r"\bcontinuity equation\b", r"\bpoisson'?s?\s+equation\b", r"\bspace charge density\b", r"\belectric field profile\b"], [r"\bcharge density\b"]),
    ("ED.junctions.zener-breakdown", [r"\bzener breakdown\b", r"\bavalanche breakdown\b", r"\bbreakdown voltage\b"], [r"\bzener\b"]),
    ("ED.junctions.opto-led-photodiode-solar", [r"\bphotodiode\b", r"\bsolar cell\b", r"\blight emitting diode\b", r"\bled\b", r"\bphotocurrent\b", r"\bopen-circuit voltage\b.*\bsolar\b", r"\bfill factor\b", r"\bresponsivity\b", r"\bquantum efficiency\b", r"\bwavelength\b.*\bbandgap\b"], [r"\bphoton\b"]),
    ("ED.junctions.mos-capacitor", [r"\bmos capacitor\b", r"\bflat-band\b", r"\bflatband\b", r"\baccumulation\b.*\binversion\b", r"\bstrong inversion\b", r"\boxide capacitance\b", r"\bwork function\b", r"\bmetal-semiconductor\b", r"\bschottky\b", r"\bohmic contact\b"], [r"\bc-v\b", r"\boxide\b", r"\bthreshold voltage\b"]),
    ("ED.junctions.mosfet-scaling", [r"\bchannel length modulation\b", r"\bshort-channel\b", r"\bvelocity saturation\b", r"\bdibl\b", r"\bdrain-induced barrier\b", r"\bsubthreshold swing\b", r"\bmosfet scaling\b", r"\bbody effect\b"], [r"\bscaling\b", r"\bsubthreshold\b"]),
    ("ED.junctions.mosfet-physics", [r"\bmosfet\b", r"\bnmos\b", r"\bpmos\b", r"\bpinch-off\b", r"\btriode region\b", r"\bsaturation region\b", r"\boxide thickness\b", r"\bdrain current\b"], [r"\bgate-source\b", r"\bv_?th\b", r"\bv_?gs\b"]),
    ("ED.junctions.bjt-physics", [r"\bbase width modulation\b", r"\bearly effect\b", r"\bbase transport factor\b", r"\bemitter injection efficiency\b", r"\bgummel\b", r"\bkirk effect\b", r"\bcurrent gain\b.*\bbjt\b", r"\breach-through\b"], [r"\bcollector\b", r"\bemitter\b", r"\bbase\b"]),
    ("ED.junctions.pn-junction", [r"\bp-n junction\b", r"\bpn junction\b", r"\bdepletion width\b", r"\bdepletion region\b", r"\bbuilt-in potential\b", r"\breverse saturation current\b", r"\bjunction capacitance\b", r"\bdiffusion capacitance\b", r"\bforward bias current\b", r"\babrupt junction\b", r"\bstep junction\b", r"\bboltzmann constant\b"], [r"\bdiode equation\b", r"\bdiode\b", r"\bforward bias\b", r"\breverse bias\b", r"\bideality factor\b", r"\bthermal voltage\b"]),
    ("ED.junctions.legacy-ic-fabrication", [r"\bczochralski\b", r"\bphotolithography\b", r"\bepitaxy\b", r"\bion implantation\b", r"\bchemical vapor deposition\b", r"\bcvd\b", r"\bdry etching\b", r"\bwafer\b"], []),

    # --- Analog Circuits (AC) ---
    ("AC.diode.clippers", [r"\bclipper\b", r"\blimiter\b", r"\bforward biased during one period\b", r"\bconduction angle\b"], [r"\bdiode\b.*\bsin\b", r"\bideal diode\b"]),
    ("AC.diode.clampers", [r"\bclamper\b", r"\bdc restorer\b"], []),
    ("AC.diode.rectifiers", [r"\brectifier\b", r"\bripple factor\b", r"\bbridge rectifier\b", r"\bpeak inverse voltage\b", r"\bhalf-wave\b", r"\bfull-wave\b"], [r"\bripple\b", r"\b4 diodes\b", r"\ball the diodes\b"]),
    ("AC.diode.voltage-regulators", [r"\bvoltage regulator\b", r"\bzener diode\b", r"\bline regulation\b", r"\bload regulation\b"], [r"\bzener\b", r"\bbreakdown region\b"]),
    ("AC.opamp.schmitt-trigger", [r"\bschmitt trigger\b", r"\bhysteresis\b", r"\bupper threshold\b", r"\blower threshold\b", r"\bcomparator\b"], []),
    ("AC.opamp.oscillators", [r"\boscillator\b", r"\bbarkhausen\b", r"\bwien[- ]bridge\b", r"\bphase-shift\b", r"\bcolpitts\b", r"\bhartley\b", r"\bcrystal oscillator\b", r"\bmultivibrator\b", r"\b555 timer\b"], [r"\boscillation\b"]),
    ("AC.opamp.active-filters", [r"\bbandpass filter\b", r"\bband-pass filter\b", r"\blow-pass filter\b", r"\bhigh-pass filter\b", r"\bnotch filter\b", r"\bactive filter\b", r"\bsallen-key\b", r"\bbutterworth\b", r"\bchebyshev\b"], [r"\bop-?amp\b", r"\bfilter\b"]),
    ("AC.opamp.integrator-differentiator", [r"\bop-?amp\b.*\bintegrator\b", r"\bdifferentiator\b", r"\bcharge amplifier\b"], [r"\bintegrator\b"]),
    ("AC.opamp.miller-compensation", [r"\bmiller compensation\b", r"\bmiller effect\b", r"\bmiller capacitance\b", r"\bpole splitting\b", r"\bnulling resistor\b", r"\bfrequency compensation\b"], [r"\bmiller\b", r"\bdominant pole\b"]),
    ("AC.opamp.phase-margin", [r"\bphase margin\b.*\bop-?amp\b", r"\bunity-gain bandwidth\b", r"\bgain-bandwidth product\b", r"\bslew rate\b", r"\bcmrr\b", r"\bpsrr\b"], [r"\bgbw\b", r"\boffset voltage\b"]),
    ("AC.opamp.inverting-noninverting-summer", [r"\bideal op-?amp\b", r"\boperational amplifier\b", r"\binverting amplifier\b", r"\bnon-inverting\b", r"\bsumming amplifier\b", r"\bvoltage follower\b", r"\binstrumentation amplifier\b", r"\bvirtual ground\b", r"\bvirtual short\b"], [r"\bop-?amp\b", r"\bopamp\b"]),
    ("AC.amplifiers.current-mirrors", [r"\bcurrent mirror\b", r"\bwidlar\b", r"\bwilson\b", r"\bcascode current\b"], []),
    ("AC.amplifiers.differential-amplifiers", [r"\bdifferential amplifier\b", r"\bdifferential pair\b", r"\bcommon-mode gain\b", r"\bdifferential gain\b", r"\btail current\b"], [r"\bcommon-mode\b", r"\bcmrr\b"]),
    ("AC.amplifiers.feedback-topologies", [r"\bvoltage-series\b", r"\bcurrent-series\b", r"\bvoltage-shunt\b", r"\bcurrent-shunt\b", r"\bseries-shunt\b", r"\bshunt-series\b", r"\bnegative feedback\b.*\bamplifier\b", r"\bfeedback amplifier\b", r"\bloop gain\b"], [r"\bdesensitivity\b", r"\bfeedback topology\b"]),
    ("AC.amplifiers.frequency-response", [r"\blow-frequency\b.*\bamplifier\b", r"\bhigh-frequency\b.*\bamplifier\b", r"\b3-db\b.*\bamplifier\b", r"\bcoupling capacitor\b", r"\bbypass capacitor\b", r"\bshort-circuit current gain\b", r"\btransition frequency\b", r"\bf_t\b"], [r"\bmidband\b"]),
    ("AC.amplifiers.small-signal-analysis", [r"\bsmall-signal\b", r"\btransconductance\b", r"\bvoltage gain\b", r"\binput impedance\b.*\bamplifier\b", r"\boutput impedance\b.*\bamplifier\b", r"\bcommon emitter\b", r"\bcommon source\b", r"\bcommon collector\b", r"\bcommon gate\b", r"\bemitter follower\b", r"\bsource follower\b", r"\bcascode\b", r"\bg_m\b", r"\br_π\b", r"\br_pi\b"], [r"\bbjt-based\b", r"\bamplifier\b", r"\bmosfet\b"]),
    ("AC.amplifiers.bjt-mosfet-biasing", [r"\bbiasing\b", r"\bbiased in the active region\b", r"\bq-point\b", r"\boperating point\b", r"\bself-bias\b", r"\bvoltage divider bias\b", r"\bthermal runaway\b", r"\bbjt\b", r"\bv_?ce\b", r"\bv_?be\b", r"\bv_?eb\b"], [r"\btransistor\b", r"\bactive region\b", r"\bbeta\b", r"\bβ\b"]),

    # --- Digital Circuits (DC) ---
    ("DC.number-sys.floating-point", [r"\bieee[- ]?754\b", r"\bfloating[- ]point\b", r"\bmantissa\b", r"\bsingle-precision\b", r"\bdouble-precision\b"], []),
    ("DC.number-sys.binary-integers-complements", [r"\b2'?s complement\b", r"\btwo'?s complement\b", r"\b1'?s complement\b", r"\bbcd\b", r"\bgray code\b", r"\bhexadecimal\b", r"\boctal\b", r"\bbase-\d+\b", r"\bradix\b", r"\bsigned integer\b", r"\bexcess-3\b"], [r"\bbinary\b", r"\bcomplement\b"]),
    ("DC.combinational.static-cmos-gates", [r"\bcmos\b.*\b(gate|inverter|logic|nand|nor|pull-up|pull-down)\b", r"\bstatic cmos\b", r"\bnoise margin\b", r"\bpass transistor\b", r"\btransmission gate\b", r"\bpropagation delay\b.*\binverter\b", r"\bpower dissipation\b.*\bcmos\b"], [r"\bcmos\b", r"\bpull-up\b", r"\bpull-down\b"]),
    ("DC.combinational.mux-demux-decoders", [r"\bmultiplexer\b", r"\bdemultiplexer\b", r"\bmux\b", r"\bdecoder\b", r"\bencoder\b", r"\bpriority encoder\b"], []),
    ("DC.combinational.adders-multipliers", [r"\bfull adder\b", r"\bhalf adder\b", r"\bripple carry\b", r"\bcarry look-?ahead\b", r"\badder\b", r"\bsubtractor\b", r"\bmultiplier\b", r"\bcomparator\b.*\bbit\b"], []),
    ("DC.combinational.boolean-kmap", [r"\bboolean\b", r"\bk-?map\b", r"\bkarnaugh\b", r"\bminterm\b", r"\bmaxterm\b", r"\bprime implicant\b", r"\bessential prime\b", r"\bsop\b", r"\bpos\b", r"\bde ?morgan\b", r"\bminority\b", r"\bmajority logic\b", r"\blogic gate\b", r"\bnand gate\b", r"\bnor gate\b", r"\bxor\b", r"\bxnor\b", r"\bdon'?t care\b"], [r"\btruth table\b", r"\blogic '1'\b", r"\blogic '0'\b", r"\bgate\b"]),
    ("DC.sequential.setup-hold-critical-path", [r"\bset-?up time\b", r"\bhold[- ]time\b", r"\bclock-to-q\b", r"\bmaximum clock frequency\b", r"\bclock skew\b", r"\bcritical path\b", r"\bsetup violation\b", r"\bhold violation\b"], [r"\bpropagation delay\b", r"\bflip-flop\b"]),
    ("DC.sequential.fsm-mealy-moore", [r"\bmealy\b", r"\bmoore\b", r"\bfinite state machine\b", r"\bfsm\b", r"\bstate diagram\b", r"\bstate transition\b", r"\bsequence detector\b"], [r"\bstates?\b"]),
    ("DC.sequential.counters-shift-registers", [r"\bcounter\b", r"\bshift register\b", r"\bring counter\b", r"\bjohnson counter\b", r"\bripple counter\b", r"\bsynchronous counter\b", r"\blfsr\b", r"\bmod-\d+\b", r"\bmodulo\b"], [r"\bregister\b", r"\bclk\b"]),
    ("DC.sequential.latches-flip-flops", [r"\bflip-flop\b", r"\bflip flop\b", r"\bd-latch\b", r"\bsr latch\b", r"\bjk flip\b", r"\bt flip\b", r"\bd flip\b", r"\bedge-triggered\b", r"\bsequential circuit\b", r"\btiming diagram\b", r"\bcharacteristic equation\b"], [r"\blatch\b", r"\bclock\b", r"\bclk\b"]),
    ("DC.converters.sample-and-hold", [r"\bsample[- ]and[- ]hold\b", r"\baperture\b", r"\bdroop rate\b", r"\bacquisition time\b"], []),
    ("DC.converters.adc", [r"\badc\b", r"\banalog-to-digital\b", r"\bflash adc\b", r"\bsuccessive approximation\b", r"\bsar adc\b", r"\bdual[- ]slope\b", r"\bsigma-delta\b", r"\bconversion time\b", r"\bquantization step\b.*\badc\b"], []),
    ("DC.converters.dac", [r"\bdac\b", r"\bdigital-to-analog\b", r"\bweighted-resistor\b", r"\br-2r\b", r"\bresolution\b.*\bdac\b", r"\bfull-scale\b.*\bdac\b"], [r"\blsb\b", r"\bmsb\b"]),
    ("DC.memory.rom-sram-dram", [r"\bsram\b", r"\bdram\b", r"\brom\b", r"\beprom\b", r"\beepron\b", r"\beeprom\b", r"\bmemory chip\b", r"\baddress line\b", r"\brefresh\b.*\bdram\b", r"\bcache\b"], [r"\bmemory\b"]),
    ("DC.coa.pipelining", [r"\bpipelin", r"\bspeedup\b", r"\bhazard\b", r"\bstall\b", r"\bclock cycles?\b.*\binstruction\b"], []),
    ("DC.coa.instructions-addressing", [r"\baddressing mode\b", r"\binstruction format\b", r"\bopcode\b", r"\bprogram counter\b", r"\bstack pointer\b", r"\brisc\b", r"\bassembly\b"], [r"\binstruction\b"]),
    ("DC.coa.alu-datapath-control", [r"\balu\b", r"\bdatapath\b", r"\bcontrol unit\b", r"\bmicroprogrammed\b"], []),
    ("DC.coa.legacy-8085-microprocessor", [r"\b8085\b", r"\b8086\b", r"\bmicroprocessor\b", r"\baccumulator\b", r"\binterrupt\b.*\btrap\b"], []),

    # --- Control Systems (CS) ---
    ("CS.modeling.signal-flow-graph", [r"\bsignal flow graph\b", r"\bmason'?s?\s+gain\b", r"\bforward path\b", r"\bnontouching loop\b", r"\bnon-touching\b"], [r"\bsfg\b"]),
    ("CS.modeling.block-diagram", [r"\bblock diagram\b", r"\bsumming junction\b", r"\btakeoff point\b"], [r"\bclosed-loop transfer\b"]),
    ("CS.modeling.transfer-function", [r"\btransfer function\b", r"\bopen-loop transfer\b", r"\bclosed-loop transfer\b", r"\bopen loop\b", r"\bclosed loop\b", r"\bunity feedback\b"], [r"\bg\s*\(\s*s\s*\)\b"]),
    ("CS.time-domain.steady-state-error", [r"\bsteady-state error\b", r"\bsteady state error\b", r"\btype-?\d\s+system\b", r"\bposition error constant\b", r"\bvelocity error constant\b", r"\bacceleration error\b", r"\bk_p\b.*\bk_v\b", r"\bunit ramp\b", r"\bparabolic input\b"], [r"\bfinal value theorem\b"]),
    ("CS.time-domain.transient-response", [r"\bovershoot\b", r"\bsettling time\b", r"\brise time\b", r"\bpeak time\b", r"\bdamping ratio\b", r"\bundamped natural frequency\b", r"\bunderdamped\b", r"\boverdamped\b", r"\bcritically damped\b", r"\bsecond-order system\b", r"\bunit-step response\b", r"\bstep response\b"], [r"\bζ\b", r"\bω_n\b"]),
    ("CS.stability.routh-hurwitz", [r"\brouth\b", r"\bhurwitz\b", r"\broots?.*with.*real parts?\b", r"\bpurely imaginary\b", r"\bright-half\b", r"\bleft-half\b", r"\bcharacteristic equation\b", r"\bin the rhp\b", r"\bin the lhp\b"], [r"\bp\s*\(\s*s\s*\)\b", r"\bs\^5\b", r"\bs\^4\b", r"\bs\^3\b"]),
    ("CS.stability.root-locus", [r"\broot locus\b", r"\bbreakaway point\b", r"\bbreak-in\b", r"\basymptotes?\b.*\bangle\b", r"\bcentroid\b.*\blocus\b", r"\bangle of departure\b", r"\bangle of arrival\b"], []),
    ("CS.freq-domain.bode-plot", [r"\bbode plot\b", r"\bbode magnitude\b", r"\bbode phase\b", r"\basymptotic magnitude\b", r"\bdb/decade\b", r"\bdb/oct\b", r"\bcorner frequency\b"], [r"\bbode\b", r"\bmagnitude plot\b"]),
    ("CS.freq-domain.nyquist-plot", [r"\bnyquist plot\b", r"\bnyquist criterion\b", r"\bnyquist contour\b", r"\bencircle\b", r"\bpolar plot\b"], [r"\bnyquist\b"]),
    ("CS.freq-domain.gain-phase-margin", [r"\bgain margin\b", r"\bphase margin\b", r"\bgain crossover\b", r"\bphase crossover\b", r"\bresonant peak\b"], []),
    ("CS.controllers.lead-lag-compensators", [r"\blead compensator\b", r"\blag compensator\b", r"\blag-lead\b", r"\blead-lag\b", r"\bcompensator\b"], []),
    ("CS.controllers.pid-controller", [r"\bpid controller\b", r"\bpi controller\b", r"\bpd controller\b", r"\bproportional-integral\b", r"\bproportional-derivative\b", r"\bcontroller\b.*\bm\s*\(\s*s\s*\)\b", r"\bk_i\s*/\s*s\b"], [r"\bcontroller\b", r"\bk_p\b", r"\bk_d\b", r"\bk_i\b"]),
    ("CS.state-space.controllability-observability", [r"\bcontrollable\b", r"\bcontrollability\b", r"\bobservable\b", r"\bobservability\b", r"\bkalman\b", r"\bstate feedback\b", r"\bpole placement\b"], []),
    ("CS.state-space.state-transition-matrix", [r"\bstate transition matrix\b", r"\bstate-space\b", r"\bstate space\b", r"\bstate equation\b", r"\be\^at\b", r"\bẋ\s*=\s*ax\b"], [r"\bstate model\b"]),

    # --- Communications (CM) ---
    ("CM.random.autocorrelation-psd", [r"\bautocorrelation\b", r"\bpower spectral density\b", r"\bpsd\b", r"\bwide-sense stationary\b", r"\bwss\b", r"\bcross-correlation\b", r"\bwiener-khinchin\b", r"\bergodic\b"], [r"\brandom process\b", r"\bstochastic\b"]),
    ("CM.random.white-noise", [r"\bwhite gaussian noise\b", r"\bawgn\b", r"\bwhite noise\b", r"\bno/2\b", r"\bn_0/2\b"], [r"\bnoise spectral\b"]),
    ("CM.random.noise-in-lti", [r"\bnoise power\b", r"\bnoise bandwidth\b", r"\bnoise figure\b", r"\bnoise temperature\b", r"\bcascaded\b.*\bnoise\b", r"\bfriis\b.*\bnoise\b"], [r"\bthermal noise\b"]),
    ("CM.analog.am-dsb-ssb-vsb", [r"\bamplitude modulation\b", r"\bdsb-sc\b", r"\bdsb\b", r"\bssb-sc\b", r"\bssb\b", r"\bvsb\b", r"\bvestigial sideband\b", r"\bmodulation index\b", r"\bcarrier power\b", r"\bsideband\b", r"\benvelope detector\b", r"\bcostas\b", r"\bovermodulation\b"], [r"\bmodulating signal\b", r"\bam wave\b", r"\bam signal\b"]),
    ("CM.analog.fm-pm-angle-mod", [r"\bfrequency modulation\b", r"\bphase modulation\b", r"\bcarson'?s?\s+rule\b", r"\bnarrowband fm\b", r"\bwideband fm\b", r"\bfrequency deviation\b", r"\bangle modulat\b", r"\bpre-emphasis\b", r"\bde-emphasis\b"], [r"\bfm signal\b", r"\bfm wave\b", r"\bbessel\b"]),
    ("CM.analog.superheterodyne-receiver", [r"\bsuperheterodyne\b", r"\bimage frequency\b", r"\bintermediate frequency\b", r"\blocal oscillator\b.*\bmixer\b"], [r"\breceiver\b.*\bif\b"]),
    ("CM.analog.snr-analog", [r"\bfigure of merit\b", r"\bpost-detection snr\b", r"\bchannel snr\b"], [r"\bsnr\b"]),
    ("CM.info-theory.mutual-information", [r"\bmutual information\b", r"\bi\s*\(\s*x\s*;\s*y\s*\)\b"], [r"\bjoint probability mass\b"]),
    ("CM.info-theory.source-coding", [r"\bhuffman\b", r"\bsource coding\b", r"\baverage codeword length\b", r"\bprefix[- ]free\b", r"\bkraft\b", r"\bcompression\b", r"\bcoding efficiency\b"], [r"\bcodeword\b"]),
    ("CM.info-theory.channel-capacity", [r"\bchannel capacity\b", r"\bshannon\b", r"\bbinary symmetric channel\b", r"\bbsc\b", r"\berasure channel\b", r"\bbec\b", r"\bdmc\b"], [r"\bcapacity\b", r"\bbits/s\b"]),
    ("CM.info-theory.entropy", [r"\bentropy\b", r"\bconditional entropy\b", r"\bjoint entropy\b", r"\binformation content\b", r"\bself-information\b", r"\bdiscrete memoryless source\b", r"\bdms\b"], [r"\bbits/symbol\b"]),
    ("CM.digital.pcm-dpcm-dm", [r"\bpcm\b", r"\bdpcm\b", r"\bdelta modulation\b", r"\bslope overload\b", r"\bgranular noise\b", r"\bquantization noise\b", r"\bquantization error\b", r"\bsqnr\b", r"\buniform quantizer\b", r"\bcompanding\b", r"\bmu-law\b", r"\ba-law\b"], [r"\bquantizer\b", r"\bquantization\b"]),
    ("CM.digital.ask-psk-fsk-qam", [r"\bbpsk\b", r"\bqpsk\b", r"\b8-?psk\b", r"\bm-?psk\b", r"\bqam\b", r"\b16-?qam\b", r"\bbfsk\b", r"\bfsk\b", r"\bbask\b", r"\book\b", r"\bconstellation\b", r"\bsignal space\b", r"\bgram-schmidt\b", r"\bsymbol rate\b", r"\bminimum distance\b", r"\beuclidean distance\b.*\bsymbol\b"], [r"\bcarrier\b", r"\bmodulation\b"]),
    ("CM.digital.isi-nyquist-criterion", [r"\binter-?symbol interference\b", r"\bisi\b", r"\braised cosine\b", r"\broll-off factor\b", r"\bnyquist criterion\b", r"\bzero isi\b", r"\beye diagram\b"], []),
    ("CM.digital.map-ml-matched-filter", [r"\bmatched filter\b", r"\bmap detector\b", r"\bmaximum likelihood\b", r"\bml detector\b", r"\bmaximum a posteriori\b", r"\bcorrelator receiver\b", r"\boptimal receiver\b", r"\bdecision threshold\b"], [r"\blikelihood\b"]),
    ("CM.digital.snr-ber", [r"\bbit error rate\b", r"\bber\b", r"\bprobability of error\b", r"\bsymbol error\b", r"\bq-function\b", r"\berfc\b", r"\be_b\s*/\s*n_0\b", r"\beb/n0\b"], [r"\berror probability\b", r"\bsnr\b"]),
    ("CM.digital.error-control-hamming-crc", [r"\bhamming\b", r"\bcrc\b", r"\bcyclic code\b", r"\bparity check\b", r"\bgenerator matrix\b", r"\blinear block code\b", r"\bminimum hamming distance\b", r"\bsyndrome\b", r"\bconvolutional code\b", r"\bviterbi\b"], [r"\bblock code\b", r"\berror correcting\b"]),
    ("CM.digital.legacy-tdma-fdma-cdma", [r"\btdma\b", r"\bfdma\b", r"\bcdma\b", r"\bspread spectrum\b", r"\bspreading code\b", r"\bprocessing gain\b"], []),

    # --- Electromagnetics (EMAG) ---
    ("EMAG.maxwell.poynting-vector", [r"\bpoynting vector\b", r"\bpoynting\b", r"\btime-averaged power density\b", r"\bpower density\b.*\bwave\b", r"\bradiated power\b"], []),
    ("EMAG.maxwell.boundary-conditions", [r"\bboundary condition\b", r"\btangential component\b", r"\bnormal component\b", r"\bsurface current density\b", r"\bperfect electric conductor\b", r"\bpec\b"], [r"\bdielectric interface\b", r"\binterface\b"]),
    ("EMAG.maxwell.differential-integral-forms", [r"\bmaxwell\b", r"\bfaraday\b", r"\bampere\b", r"\bdisplacement current\b", r"\bmagnetic flux\b", r"\bflux-density\b", r"\btime-varying magnetic\b", r"\binduced emf\b", r"\bcircuit loop\b.*\bmagnetic\b", r"\bloop area\b", r"\bgauss'?s?\s+law\b", r"\bcurl\b.*\belectric field\b"], [r"\bmagnetic field\b", r"\belectric field\b", r"\btesla\b", r"\bweber\b"]),
    ("EMAG.waves.skin-depth", [r"\bskin depth\b", r"\bgood conductor\b", r"\blossy medium\b", r"\bloss tangent\b", r"\battenuation constant\b", r"\bconductor\b.*\bconductivity\b"], [r"\bpenetration depth\b"]),
    ("EMAG.waves.polarization", [r"\bcircularly polarized\b", r"\belliptically polarized\b", r"\blinearly polarized\b", r"\bpolarization\b", r"\bleft-hand circular\b", r"\bright-hand circular\b", r"\blhcp\b", r"\brhcp\b"], []),
    ("EMAG.waves.reflection-refraction", [r"\bbrewster\b", r"\bsnell\b", r"\btotal internal reflection\b", r"\bcritical angle\b", r"\boblique incidence\b", r"\bnormal incidence\b", r"\bparallel polarization\b", r"\bperpendicular polarization\b", r"\breflected wave\b", r"\btransmitted wave\b", r"\bfresnel\b"], [r"\breflection coefficient\b"]),
    ("EMAG.waves.phase-group-velocity", [r"\bphase velocity\b", r"\bgroup velocity\b", r"\bdispersion\b", r"\bphase constant\b"], [r"\bpropagation constant\b"]),
    ("EMAG.waves.uniform-plane-waves", [r"\buniform plane wave\b", r"\bplane wave\b", r"\bintrinsic impedance\b", r"\bwave equation\b", r"\bfree space\b.*\bwave\b", r"\belectromagnetic wave\b", r"\btem wave\b"], [r"\bwavelength\b", r"\bpermittivity\b", r"\bpermeability\b"]),
    ("EMAG.tx-lines.smith-chart", [r"\bsmith chart\b"], []),
    ("EMAG.tx-lines.s-parameters", [r"\bs-parameter", r"\bscattering parameter", r"\bscattering matrix\b", r"\bs_?11\b", r"\bs_?21\b", r"\breturn loss\b", r"\binsertion loss\b"], []),
    ("EMAG.tx-lines.impedance-matching", [r"\bquarter-wave\b", r"\bstub\b", r"\bsingle-stub\b", r"\bimpedance match", r"\bvswr\b", r"\bstanding wave ratio\b", r"\breflection coefficient\b.*\bline\b", r"\baverage incident power\b"], [r"\bmatched load\b", r"\bvoltage maxima\b", r"\bvoltage minima\b"]),
    ("EMAG.tx-lines.characteristic-impedance", [r"\btransmission line\b", r"\bcharacteristic impedance\b", r"\blossless.*line\b", r"\binput impedance\b.*\bline\b", r"\bcoaxial\b", r"\btelegrapher\b", r"\bterminated with a load\b", r"\bterminated in a\b", r"\bopen-circuited\b.*\bline\b", r"\bshort-circuited\b.*\bline\b"], [r"\bz_?0\b", r"\bz_?l\b"]),
    ("EMAG.guided.optical-fiber", [r"\boptical fiber\b", r"\boptical fibre\b", r"\bnumerical aperture\b", r"\bstep-index\b", r"\bgraded-index\b", r"\bacceptance angle\b", r"\bv-number\b", r"\bcore\b.*\bcladding\b"], [r"\brefractive index\b"]),
    ("EMAG.guided.rectangular-circular-waveguide", [r"\bwaveguide\b", r"\bdominant mode\b", r"\bte_?10\b", r"\bte_?11\b", r"\btm_?11\b", r"\btm_?01\b", r"\bcutoff frequency\b.*\bwaveguide\b", r"\bguide wavelength\b", r"\bwave impedance\b.*\bmode\b"], [r"\brectangular\b", r"\bcircular\b"]),
    ("EMAG.antennas.linear-arrays", [r"\bantenna array\b", r"\barray factor\b", r"\bbroadside\b", r"\bend-fire\b", r"\bendfire\b", r"\buniform linear array\b", r"\btwo isotropic\b"], [r"\bisotropic\b", r"\barray\b"]),
    ("EMAG.antennas.friis-radiation-pattern", [r"\bfriis\b", r"\bradiation pattern\b", r"\bbeamwidth\b", r"\bhpbw\b", r"\bdirectivity\b", r"\bantenna gain\b", r"\bradiation resistance\b", r"\beffective area\b", r"\beffective aperture\b", r"\beirp\b"], [r"\bantenna\b", r"\bisotropic\b"]),
    ("EMAG.antennas.dipole-monopole", [r"\bdipole\b", r"\bmonopole\b", r"\bhertzian\b", r"\bhalf-wave dipole\b", r"\bquarter-wave monopole\b"], []),
]


@dataclass
class KeyRecord:
    raw_q_num: int
    q_num: int
    section: str
    q_type: str
    marks: int
    raw_key: str
    marks_to_all: bool
    choices: list[str] | None
    nat_ranges: list[dict[str, float | int]] | None
    key_valid: bool
    alt_choices: list[list[str]] | None = None
    key_note: str | None = None


@dataclass
class QuestionSegment:
    page_idx: int
    row_bbox: tuple[float, float, float, float]
    col1_bbox: tuple[float, float, float, float]
    kind: str  # "stem" | "diagram" | "option"
    option_key: str | None
    text: str


@dataclass
class ParsedQuestion:
    q_num: int
    segments: list[QuestionSegment] = field(default_factory=list)


def load_taxonomy() -> tuple[set[str], set[str], set[str]]:
    data = json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))
    subjects = set(data["subjects"].keys())
    valid_tags: set[str] = set()
    legacy_oos: set[str] = set()
    for subj_code, subj in data["subjects"].items():
        for topic, subtopics in subj["topics"].items():
            for sub in subtopics:
                valid_tags.add(f"{subj_code}.{topic}.{sub}")
        for tag in subj.get("legacy_oos_tags", []):
            legacy_oos.add(tag)

    # Fail fast if any rule targets a tag not in taxonomy/gate2027-ec.json
    for tag, _, _ in TAG_RULES:
        if tag not in valid_tags:
            raise ValueError(f"TAG_RULES references unknown taxonomy tag: {tag}")
    return subjects, valid_tags, legacy_oos


def parse_number(text: str) -> int | float:
    val = float(text)
    if "." not in text and "e" not in text.lower():
        return int(text)
    return int(val) if val.is_integer() and text.endswith(".0") and text.count(".") == 1 and False else val


def clean_pdf_text(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\u00a0", " ").replace("\r\n", "\n").replace("\r", "\n")
    # Replace PDF soft-hyphen replacement glyphs between word characters (e.g. nonzero -> non-zero)
    text = re.sub(r"(?<=[A-Za-z0-9])\ufffd(?=[A-Za-z0-9])", "-", text)
    # Normalize curly dashes in prose only minimally; trim per-line trailing spaces
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n")]
    # Collapse excessive blank lines
    out: list[str] = []
    for ln in lines:
        if ln == "" and (not out or out[-1] == ""):
            continue
        out.append(ln)
    return "\n".join(out).strip()


def negative_info(q_type: str, marks: int) -> tuple[str, float | int]:
    if q_type in {"MSQ", "NAT"}:
        return "0", 0
    if marks == 1:
        return "1/3", 0.3333
    return "2/3", 0.6667


def parse_key_payload(
    q_type: str, raw_key: str
) -> tuple[bool, list[str] | None, list[list[str]] | None, list[dict[str, float | int]] | None, bool, str | None]:
    """Return (marks_to_all, choices, alt_choices, nat_ranges, key_valid, note)."""
    cleaned = re.sub(r"\s+", " ", raw_key or "").strip()
    upper = cleaned.upper().rstrip("*").strip()
    if upper == "MTA" or upper.startswith("MTA"):
        return True, None, None, None, True, None

    if q_type in {"MCQ", "MSQ"}:
        if OR_SPLIT_RE.search(cleaned):
            alts = OR_SPLIT_RE.split(cleaned)
            parsed_alts: list[list[str]] = []
            seen_alts: set[tuple[str, ...]] = set()
            for alt_raw in alts:
                tokens = [c.strip().upper() for c in re.split(r"[;,]", alt_raw) if c.strip()]
                if not tokens or any(c not in VALID_CHOICES for c in tokens) or len(tokens) != len(set(tokens)):
                    return False, None, None, None, False, f"Invalid alternative in {q_type} key '{cleaned}'"
                if q_type == "MCQ" and len(tokens) != 1:
                    return False, None, None, None, False, f"MCQ alternative has multiple choices in '{cleaned}'"
                norm = sorted(tokens)
                key_t = tuple(norm)
                if key_t not in seen_alts:
                    seen_alts.add(key_t)
                    parsed_alts.append(norm)
            if len(parsed_alts) >= 2:
                return False, parsed_alts[0], parsed_alts, None, True, None
            if len(parsed_alts) == 1:
                return False, parsed_alts[0], None, None, True, None
            return False, None, None, None, False, f"Unparseable multi-alternative {q_type} key '{cleaned}'"

        tokens = [c.strip().upper() for c in re.split(r"[;,]", cleaned) if c.strip()]
        if not tokens or any(c not in VALID_CHOICES for c in tokens) or len(tokens) != len(set(tokens)):
            return False, None, None, None, False, f"Invalid {q_type} choices '{cleaned}'"
        if q_type == "MCQ" and len(tokens) != 1:
            return False, sorted(tokens), None, None, False, f"MCQ key has multiple choices '{cleaned}'"
        return False, sorted(tokens), None, None, True, None

    if q_type == "NAT":
        segments = OR_SPLIT_RE.split(cleaned)
        ranges: list[dict[str, float | int]] = []
        for seg in segments:
            seg = seg.strip()
            m_range = NAT_RANGE_RE.match(seg)
            if m_range:
                lo = parse_number(m_range.group(1))
                hi = parse_number(m_range.group(2))
                if lo > hi:
                    return False, None, None, None, False, f"NAT range inverted in '{cleaned}'"
                ranges.append({"min": lo, "max": hi})
                continue
            m_single = NAT_SINGLE_RE.match(seg)
            if m_single:
                val = parse_number(m_single.group(1))
                ranges.append({"min": val, "max": val})
                continue
            return False, None, None, None, False, f"Unparseable NAT key segment '{seg}' in '{cleaned}'"
        return False, None, None, ranges, True, None

    return False, None, None, None, False, f"Unknown question type '{q_type}'"


def detect_key_columns(header_row: list[str | None]) -> dict[str, int] | None:
    cols: dict[str, int] = {}
    for idx, cell in enumerate(header_row):
        norm = re.sub(r"\s+", " ", (cell or "")).strip().lower()
        if not norm:
            continue
        if ("q." in norm or norm.startswith("q")) and "no" in norm and "q_num" not in cols:
            cols["q_num"] = idx
        elif "type" in norm or "(qt)" in norm:
            cols["q_type"] = idx
        elif "section" in norm or "subject" in norm or "(sn)" in norm:
            cols["section"] = idx
        elif "key" in norm or "range" in norm or "(ky)" in norm:
            cols["key"] = idx
        elif "mark" in norm and "neg" not in norm:
            cols["marks"] = idx
    required = {"q_num", "q_type", "section", "key", "marks"}
    return cols if required.issubset(cols.keys()) else None


def parse_answer_key_pdf(key_pdf: Path) -> tuple[dict[int, KeyRecord], list[str]]:
    """Parse official answer key PDF table into normalized q_num -> KeyRecord."""
    warnings: list[str] = []
    raw_rows: list[tuple[int, str, str, str, int]] = []

    with pdfplumber.open(key_pdf) as pdf:
        col_map: dict[str, int] | None = None
        for page_idx, page in enumerate(pdf.pages):
            tables = page.extract_tables() or []
            page_parsed = 0
            for table in tables:
                for row in table:
                    if not row:
                        continue
                    detected = detect_key_columns(row)
                    if detected:
                        col_map = detected
                        continue
                    if not col_map or max(col_map.values()) >= len(row):
                        continue
                    q_txt = (row[col_map["q_num"]] or "").strip()
                    if not re.match(r"^\d+$", q_txt):
                        continue
                    q_type = re.sub(r"\s+", "", (row[col_map["q_type"]] or "")).upper()
                    section = re.sub(r"\s+", "", (row[col_map["section"]] or "")).upper()
                    raw_key = re.sub(r"\s+", " ", (row[col_map["key"]] or "")).strip()
                    marks_txt = re.sub(r"\s+", "", (row[col_map["marks"]] or "")).strip()
                    if not marks_txt.isdigit():
                        warnings.append(f"Key PDF p.{page_idx + 1} Q.{q_txt}: invalid marks '{marks_txt}'")
                        continue
                    raw_rows.append((int(q_txt), section, q_type, raw_key, int(marks_txt)))
                    page_parsed += 1

            # Fallback regex on extracted page text when table extraction yields no rows
            if page_parsed == 0:
                text = page.extract_text() or ""
                for line in text.splitlines():
                    m = KEY_LINE_FALLBACK_RE.match(line)
                    if m:
                        raw_rows.append(
                            (int(m.group(1)), m.group(3).upper(), m.group(2).upper(), m.group(4).strip(), int(m.group(5)))
                        )
                        page_parsed += 1

    if not raw_rows:
        warnings.append(
            f"No answer key rows could be extracted from '{key_pdf.name}' "
            "(it may be scanned/image-based; official_key_verified remains false)."
        )
        return {}, warnings

    # Detect GA/EC numbering restart (e.g., GATE 2021: GA 1..10, EC 1..55)
    max_ga = max((q for q, sec, _, _, _ in raw_rows if sec == "GA"), default=0)
    ec_restarts = any(sec == "EC" and q <= max_ga for q, sec, _, _, _ in raw_rows) and max_ga > 0

    records: dict[int, KeyRecord] = {}
    for raw_q, section, q_type, raw_key, marks in raw_rows:
        norm_q = (max_ga + raw_q) if (ec_restarts and section == "EC") else raw_q
        mta, choices, alt_choices, nat_ranges, key_valid, note = parse_key_payload(q_type, raw_key)
        if marks not in {1, 2}:
            key_valid = False
            note = f"Unexpected marks value {marks}"
        if section not in {"GA", "EC"}:
            key_valid = False
            note = f"Unexpected section '{section}'"
        if norm_q in records:
            warnings.append(f"Duplicate normalized key entry for Q.{norm_q} (raw {section} Q.{raw_q})")
            records[norm_q].key_valid = False
            records[norm_q].key_note = f"Duplicate key entry for Q.{norm_q}"
            continue
        records[norm_q] = KeyRecord(
            raw_q_num=raw_q,
            q_num=norm_q,
            section=section,
            q_type=q_type,
            marks=marks,
            raw_key=raw_key,
            marks_to_all=mta,
            choices=choices,
            nat_ranges=nat_ranges,
            key_valid=key_valid,
            alt_choices=alt_choices,
            key_note=note,
        )

    return records, warnings


def find_repeating_image_xrefs(doc: pymupdf.Document) -> set[int]:
    """Identify watermarks and headers repeated across pages so they are never treated as diagrams."""
    num_pages = len(doc)
    if num_pages < 3:
        return set()
    xref_pages: Counter[int] = Counter()
    for page in doc:
        seen: set[int] = set()
        for info in page.get_image_info(xrefs=True):
            xref = info.get("xref", 0)
            if xref and xref not in seen:
                xref_pages[xref] += 1
                seen.add(xref)
    threshold = max(2, int(num_pages * 0.4))
    return {xref for xref, count in xref_pages.items() if count >= threshold}


def rect_intersects(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 0.0) -> bool:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return not (ax1 < bx0 - pad or ax0 > bx1 + pad or ay1 < by0 - pad or ay0 > by1 + pad)


def rect_contained(inner: tuple[float, float, float, float], outer: tuple[float, float, float, float], inset: float = 2.0) -> bool:
    ix0, iy0, ix1, iy1 = inner
    ox0, oy0, ox1, oy1 = outer
    return ix0 >= ox0 + inset and ix1 <= ox1 - inset and iy0 >= oy0 + inset and iy1 <= oy1 - inset


def is_watermark_color(rgb: tuple[float, ...] | None) -> bool:
    if not rgb:
        return False
    # Ignore very light pastel/gray watermark strokes
    if len(rgb) == 3:
        r, g, b = rgb
        return (r > 0.72 and g > 0.72 and b > 0.72) or (g > 0.80 and r > 0.65 and b > 0.65)
    if len(rgb) == 1:
        return rgb[0] > 0.72
    return False


def inspect_bbox_visuals(
    page: pymupdf.Page,
    bbox: tuple[float, float, float, float],
    rep_xrefs: set[int],
) -> dict[str, Any]:
    """Inspect non-watermark images, interior vector drawings, and 2D math cues inside bbox."""
    page_area = max(page.rect.width * page.rect.height, 1.0)
    page_text_len = len((page.get_text("text") or "").strip())

    # 1. Non-watermark embedded images intersecting bbox
    img_bboxes: list[tuple[float, float, float, float]] = []
    for info in page.get_image_info(xrefs=True):
        xref = info.get("xref", 0)
        if xref in rep_xrefs:
            continue
        ib = tuple(float(v) for v in info["bbox"])
        if not rect_intersects(ib, bbox, pad=-1.5):
            continue
        i_area = max(0.0, (ib[2] - ib[0]) * (ib[3] - ib[1]))
        # Ignore full-page watermark image only when page has real text
        if i_area / page_area > 0.45 and page_text_len > 100:
            continue
        # Clip image bbox to cell bbox
        clipped = (max(ib[0], bbox[0]), max(ib[1], bbox[1]), min(ib[2], bbox[2]), min(ib[3], bbox[3]))
        if clipped[2] - clipped[0] > 4 and clipped[3] - clipped[1] > 4:
            img_bboxes.append(clipped)

    # 2. Non-border vector drawings completely inside bbox (excluding light watermarks)
    drawing_bboxes: list[tuple[float, float, float, float]] = []
    frac_bars = 0
    for d in page.get_drawings():
        r = d.get("rect")
        if r is None:
            continue
        db = (float(r.x0), float(r.y0), float(r.x1), float(r.y1))
        if not rect_contained(db, bbox, inset=3.0):
            continue
        w = db[2] - db[0]
        h = db[3] - db[1]
        if w < 1.5 and h < 1.5:
            continue
        color = d.get("color") or d.get("fill")
        if is_watermark_color(color):
            continue
        if h <= 2.5 and 3.0 <= w <= 80.0:
            frac_bars += 1
        drawing_bboxes.append(db)

    # 3. Text spans & 2D math cues inside bbox
    clip_rect = pymupdf.Rect(*bbox)
    text_dict = page.get_text("dict", clip=clip_rect)
    math_spans: list[tuple[float, float, float, float, str]] = []
    heavy_char_hits = 0
    bad_repl_chars = 0
    all_chars = 0
    for blk in text_dict.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            for span in line.get("spans", []):
                stext = span.get("text", "")
                if not stext.strip():
                    continue
                all_chars += len(stext.strip())
                if any(ch in HEAVY_MATH_CHARS for ch in stext):
                    heavy_char_hits += 1
                if "\ufffd" in stext:
                    # Exclude hyphenation replacement like nonzero
                    cleaned = re.sub(r"(?<=[A-Za-z0-9])\ufffd(?=[A-Za-z0-9])", "-", stext)
                    if "\ufffd" in cleaned:
                        bad_repl_chars += 1
                font_low = (span.get("font") or "").lower()
                if any(hint in font_low for hint in MATH_FONT_HINTS):
                    sb = tuple(float(v) for v in span["bbox"])
                    math_spans.append((*sb, stext))

    # Check for vertically stacked math spans (fractions / matrix rows / limits above+below sum)
    stacked_math_pairs = 0
    for i in range(len(math_spans)):
        x0a, y0a, x1a, y1a, ta = math_spans[i]
        if not ta.strip():
            continue
        cy_a = 0.5 * (y0a + y1a)
        for j in range(i + 1, len(math_spans)):
            x0b, y0b, x1b, y1b, tb = math_spans[j]
            if not tb.strip():
                continue
            overlap_x = min(x1a, x1b) - max(x0a, x0b)
            dy = abs(0.5 * (y0b + y1b) - cy_a)
            if overlap_x > 1.5 and 5.0 <= dy <= 28.0:
                stacked_math_pairs += 1
                if stacked_math_pairs >= 2:
                    break
        if stacked_math_pairs >= 2:
            break

    # Detect non-trivial diagram drawings (excluding isolated fraction bars/underlines)
    non_bar_drawings = [
        db for db in drawing_bboxes if not ((db[3] - db[1]) <= 2.5 and (db[2] - db[0]) <= 80.0)
    ]
    has_diagram_drawings = len(non_bar_drawings) >= 3
    has_images = len(img_bboxes) > 0
    # Text overlapping/surrounding stem images or vector diagrams (e.g., Q.4 labels, Q.8 circle labels)
    text_beside_image = False
    visual_boxes = list(img_bboxes) + (non_bar_drawings if has_diagram_drawings else [])
    if visual_boxes:
        vb = union_bbox(visual_boxes)
        for blk in text_dict.get("blocks", []):
            if blk.get("type") != 0:
                continue
            for line in blk.get("lines", []):
                lt = "".join(s.get("text", "") for s in line.get("spans", [])).strip()
                if not lt:
                    continue
                lb = tuple(float(v) for v in line["bbox"])
                # Check if short label/text overlaps or sits right around the visual bbox
                if rect_intersects(lb, vb, pad=18.0):
                    # Ignore normal full-width question prose sitting purely above the diagram (gap > 6pt)
                    is_prose_above = lb[3] < vb[1] - 6.0 and (lb[2] - lb[0]) > 0.55 * (bbox[2] - bbox[0])
                    # Ignore short label only if strictly inside dedicated diagram row handled separately
                    if not is_prose_above:
                        overlap_y = min(lb[3], vb[3]) - max(lb[1], vb[1])
                        if overlap_y > 0 or (vb[1] - 18.0 <= lb[3] <= vb[1] + 2.0) or (vb[3] - 2.0 <= lb[1] <= vb[3] + 18.0):
                            text_beside_image = True
                            break
            if text_beside_image:
                break

    heavy_math = (
        heavy_char_hits > 0
        or bad_repl_chars > 0
        or frac_bars >= 1
        or stacked_math_pairs >= 1
    )
    # Tight fraction-only drawings inside prose: if frac_bars is the only drawing, treat as math, not schematic
    return {
        "img_bboxes": img_bboxes,
        "drawing_bboxes": drawing_bboxes,
        "has_images": has_images,
        "has_diagram_drawings": has_diagram_drawings,
        "text_beside_image": text_beside_image,
        "heavy_math": heavy_math,
        "heavy_char_hits": heavy_char_hits,
        "stacked_math_pairs": stacked_math_pairs,
        "frac_bars": frac_bars,
        "all_chars": all_chars,
    }


def extract_cell_text(page: pdfplumber.page.Page, bbox: tuple[float, float, float, float]) -> str:
    clipped = page.within_bbox(bbox, relative=False, strict=False)
    return clean_pdf_text(clipped.extract_text() or "")


def parse_question_pdf(q_pdf: Path) -> list[ParsedQuestion]:
    """Segment bordered question tables across all pages into ordered ParsedQuestion records."""
    questions: list[ParsedQuestion] = []
    current: ParsedQuestion | None = None

    with pdfplumber.open(q_pdf) as pdf:
        for page_idx, page in enumerate(pdf.pages):
            tables = sorted(page.find_tables() or [], key=lambda t: t.bbox[1])
            for table in tables:
                extracted_rows = table.extract() or []
                for row_idx, row_obj in enumerate(table.rows):
                    if row_idx >= len(extracted_rows):
                        break
                    cells = row_obj.cells
                    if not cells or len(cells) < 2 or cells[0] is None or cells[1] is None:
                        continue
                    c0_text = (extracted_rows[row_idx][0] or "").strip()
                    c1_text = clean_pdf_text(extracted_rows[row_idx][1] or "")
                    c0_bbox = tuple(float(v) for v in cells[0])
                    c1_bbox = tuple(float(v) for v in cells[1])
                    row_bbox = (
                        min(c0_bbox[0], c1_bbox[0]),
                        min(c0_bbox[1], c1_bbox[1]),
                        max(c0_bbox[2], c1_bbox[2]),
                        max(c0_bbox[3], c1_bbox[3]),
                    )

                    m_q = Q_START_RE.match(c0_text)
                    if m_q:
                        current = ParsedQuestion(q_num=int(m_q.group(1)))
                        questions.append(current)
                        current.segments.append(
                            QuestionSegment(
                                page_idx=page_idx,
                                row_bbox=row_bbox,
                                col1_bbox=c1_bbox,
                                kind="stem",
                                option_key=None,
                                text=c1_text,
                            )
                        )
                        continue

                    if current is None:
                        continue

                    m_opt = OPT_LABEL_RE.match(c0_text)
                    if m_opt:
                        current.segments.append(
                            QuestionSegment(
                                page_idx=page_idx,
                                row_bbox=row_bbox,
                                col1_bbox=c1_bbox,
                                kind="option",
                                option_key=m_opt.group(1),
                                text=c1_text,
                            )
                        )
                        continue

                    # Blank col-0 continuation or dedicated diagram row
                    if not c0_text:
                        has_opt_already = any(s.kind == "option" for s in current.segments)
                        seg_kind = "diagram" if (not c1_text or has_opt_already) else "stem"
                        current.segments.append(
                            QuestionSegment(
                                page_idx=page_idx,
                                row_bbox=row_bbox,
                                col1_bbox=c1_bbox,
                                kind=seg_kind,
                                option_key=None,
                                text=c1_text,
                            )
                        )

    return questions


SECTION_HEADER_RE = re.compile(
    r"^(?:Q\.\d+\s*[–—-]\s*Q\.\d+|General\s+Aptitude|Electronics\s+(?:and|&)\s+Communication)",
    re.IGNORECASE,
)


def tight_content_bbox(
    page: pymupdf.Page,
    band: tuple[float, float, float, float],
    rep_xrefs: set[int],
) -> tuple[float, float, float, float]:
    """Shrink a horizontal band vertically/horizontally to non-watermark content."""
    bx0, by0, bx1, by1 = band
    clip = pymupdf.Rect(*band)
    ys: list[tuple[float, float]] = []
    xs: list[tuple[float, float]] = []

    for blk in page.get_text("dict", clip=clip).get("blocks", []):
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            lt = "".join(s.get("text", "") for s in line.get("spans", [])).strip()
            if not lt:
                continue
            lx0, ly0, lx1, ly1 = (float(v) for v in line["bbox"])
            if ly1 < by0 or ly0 > by1:
                continue
            ys.append((max(by0, ly0), min(by1, ly1)))
            xs.append((max(bx0, lx0), min(bx1, lx1)))

    for info in page.get_image_info(xrefs=True):
        if info.get("xref", 0) in rep_xrefs:
            continue
        ib = tuple(float(v) for v in info["bbox"])
        if rect_intersects(ib, band, pad=-1.5):
            ys.append((max(by0, ib[1]), min(by1, ib[3])))
            xs.append((max(bx0, ib[0]), min(bx1, ib[2])))

    for d in page.get_drawings():
        r = d.get("rect")
        if r is None:
            continue
        db = (float(r.x0), float(r.y0), float(r.x1), float(r.y1))
        if not rect_intersects(db, band, pad=-1.0):
            continue
        color = d.get("color") or d.get("fill")
        if is_watermark_color(color):
            continue
        if db[2] - db[0] < 1.0 and db[3] - db[1] < 1.0:
            continue
        ys.append((max(by0, db[1]), min(by1, db[3])))
        xs.append((max(bx0, db[0]), min(bx1, db[2])))

    if not ys or not xs:
        return band
    return (
        max(bx0, min(p[0] for p in xs) - 2.0),
        max(by0, min(p[0] for p in ys) - 2.0),
        min(bx1, max(p[1] for p in xs) + 2.0),
        min(by1, max(p[1] for p in ys) + 2.0),
    )


def parse_borderless_question_pdf(q_pdf: Path) -> list[ParsedQuestion]:
    """Fallback segmenter for borderless digital GATE PDFs (e.g. GATE 2024 IISc Bengaluru)."""
    doc = pymupdf.open(str(q_pdf))
    rep_xrefs = find_repeating_image_xrefs(doc)
    questions: list[ParsedQuestion] = []
    current: ParsedQuestion | None = None

    for page_idx, page in enumerate(doc):
        ph = float(page.rect.height)
        pw = float(page.rect.width)
        top_limit = 50.0
        bot_limit = ph - 60.0
        row_x0 = 64.0
        row_x1 = pw - 50.0
        col1_x0 = 112.0

        words = page.get_text("words")
        # Group words by (block, line) to check section headers
        line_texts: dict[tuple[int, int], list[tuple]] = {}
        for w in words:
            line_texts.setdefault((w[5], w[6]), []).append(w)

        anchors: list[tuple[float, str, int | str]] = []
        section_ys: list[float] = []
        for (bno, lno), lwords in line_texts.items():
            lwords.sort(key=lambda item: item[0])
            lx0 = float(lwords[0][0])
            ly0 = float(lwords[0][1])
            if ly0 < top_limit or ly0 > bot_limit:
                continue
            joined = " ".join(w[4] for w in lwords).strip()
            if SECTION_HEADER_RE.match(joined) and any(
                kw in joined.lower() for kw in ("carry", "general aptitude", "electronics", "mark")
            ):
                section_ys.append(ly0)
                continue
            first = lwords[0][4]
            if 70.0 <= lx0 <= 92.0 and re.match(r"^Q\.\d+$", first):
                anchors.append((ly0, "q", int(first[2:])))
            elif 70.0 <= lx0 <= 92.0 and re.match(r"^\([A-D]\)$", first):
                anchors.append((ly0, "opt", first[1]))

        anchors.sort(key=lambda a: a[0])
        if not anchors:
            # Pure continuation page (if any)
            if current is not None:
                band = (row_x0, top_limit, row_x1, bot_limit)
                c_txt = clean_pdf_text(page.get_text("text", clip=pymupdf.Rect(col1_x0, top_limit, row_x1, bot_limit)) or "")
                t_row = tight_content_bbox(page, band, rep_xrefs)
                if c_txt:
                    has_opt = any(s.kind == "option" for s in current.segments)
                    current.segments.append(
                        QuestionSegment(
                            page_idx=page_idx,
                            row_bbox=t_row,
                            col1_bbox=(col1_x0, t_row[1], t_row[2], t_row[3]),
                            kind="diagram" if has_opt else "stem",
                            option_key=None,
                            text=c_txt,
                        )
                    )
            continue

        # Continuation slice above first anchor if any non-header content exists
        first_y = max(top_limit, anchors[0][0] - (18.0 if anchors[0][1] == "q" else 6.0))
        if current is not None and first_y - top_limit > 14.0:
            # Skip section header lines right above the first question
            pre_end = min([first_y] + [sy - 2.0 for sy in section_ys if top_limit < sy < first_y])
            if pre_end - top_limit > 14.0:
                pre_band = (row_x0, top_limit, row_x1, pre_end)
                pre_col1 = (col1_x0, top_limit, row_x1, pre_end)
                pre_txt = clean_pdf_text(page.get_text("text", clip=pymupdf.Rect(*pre_col1)) or "")
                pre_vis = inspect_bbox_visuals(page, pre_col1, rep_xrefs)
                if pre_txt or pre_vis["has_images"] or pre_vis["has_diagram_drawings"]:
                    t_row = tight_content_bbox(page, pre_band, rep_xrefs)
                    has_opt = any(s.kind == "option" for s in current.segments)
                    current.segments.append(
                        QuestionSegment(
                            page_idx=page_idx,
                            row_bbox=t_row,
                            col1_bbox=(col1_x0, t_row[1], t_row[2], t_row[3]),
                            kind="diagram" if (not pre_txt or has_opt) else "stem",
                            option_key=None,
                            text=pre_txt,
                        )
                    )

        for idx, (ay, kind, val) in enumerate(anchors):
            top_pad = 18.0 if kind == "q" else 8.0
            seg_y0 = max(top_limit, ay - top_pad)
            if idx > 0:
                seg_y0 = max(seg_y0, anchors[idx - 1][0] + 6.0)
            if idx + 1 < len(anchors):
                next_pad = 18.0 if anchors[idx + 1][1] == "q" else 8.0
                next_y = max(seg_y0 + 6.0, anchors[idx + 1][0] - next_pad)
            else:
                next_y = bot_limit
            # Stop before any section header sitting between this anchor and the next
            between_secs = [sy - 3.0 for sy in section_ys if seg_y0 + 8.0 < sy < next_y]
            seg_y1 = min([next_y] + between_secs) if between_secs else next_y
            if seg_y1 <= seg_y0 + 6.0:
                seg_y1 = next_y

            raw_band = (row_x0, seg_y0, row_x1, seg_y1)
            t_row = tight_content_bbox(page, raw_band, rep_xrefs)
            # Keep left margin label Q.n / (A)-(D) inside row_bbox even if content bbox shifts right
            t_row = (min(t_row[0], row_x0 + 6.0), min(t_row[1], seg_y0), t_row[2], t_row[3])
            col1_bb = (col1_x0, t_row[1], max(col1_x0 + 10.0, t_row[2]), max(t_row[1] + 10.0, t_row[3]))
            c_txt = clean_pdf_text(page.get_text("text", clip=pymupdf.Rect(*col1_bb)) or "")

            if kind == "q":
                current = ParsedQuestion(q_num=int(val))
                questions.append(current)
                current.segments.append(
                    QuestionSegment(
                        page_idx=page_idx,
                        row_bbox=t_row,
                        col1_bbox=col1_bb,
                        kind="stem",
                        option_key=None,
                        text=c_txt,
                    )
                )
            elif kind == "opt" and current is not None:
                current.segments.append(
                    QuestionSegment(
                        page_idx=page_idx,
                        row_bbox=t_row,
                        col1_bbox=col1_bb,
                        kind="option",
                        option_key=str(val),
                        text=c_txt,
                    )
                )

    doc.close()
    return questions


def union_bbox(bboxes: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float]:
    return (
        min(b[0] for b in bboxes),
        min(b[1] for b in bboxes),
        max(b[2] for b in bboxes),
        max(b[3] for b in bboxes),
    )


def pad_and_clamp_rect(
    bbox: tuple[float, float, float, float],
    page_rect: pymupdf.Rect,
    pad: float,
) -> pymupdf.Rect:
    return pymupdf.Rect(
        max(page_rect.x0, bbox[0] - pad),
        max(page_rect.y0, bbox[1] - pad),
        min(page_rect.x1, bbox[2] + pad),
        min(page_rect.y1, bbox[3] + pad),
    )


def render_stitched_crop(
    doc: pymupdf.Document,
    page_bboxes: list[tuple[int, tuple[float, float, float, float]]],
    out_path: Path,
    dpi: int,
    pad: float = 4.0,
) -> None:
    """Render one or more page clips at `dpi` and stitch vertically into a single crisp PNG."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if len(page_bboxes) == 1:
        pidx, bb = page_bboxes[0]
        page = doc[pidx]
        rect = pad_and_clamp_rect(bb, page.rect, pad)
        pix = page.get_pixmap(dpi=dpi, clip=rect, alpha=False)
        pix.save(str(out_path))
        return

    images: list[Image.Image] = []
    for pidx, bb in page_bboxes:
        page = doc[pidx]
        rect = pad_and_clamp_rect(bb, page.rect, pad)
        pix = page.get_pixmap(dpi=dpi, clip=rect, alpha=False)
        im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        images.append(im)

    gap = 10
    canvas_w = max(im.width for im in images)
    canvas_h = sum(im.height for im in images) + gap * (len(images) - 1)
    canvas = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
    y = 0
    for im in images:
        canvas.paste(im, (0, y))
        y += im.height + gap
    canvas.save(out_path, format="PNG")


def extract_unit(stem_text: str) -> str | None:
    # Prefer parenthetical unit specifications tied to the answer blank (e.g. "(in ms, rounded off...)")
    parens = re.findall(r"\(([^)]*)\)", stem_text)
    answer_parens = [p for p in parens if re.search(r"\b(rounded|nearest|decimal|integer|answer)\b", p, re.IGNORECASE)]
    other_parens = [p for p in parens if p not in answer_parens]
    search_scopes = answer_parens + other_parens + [stem_text]
    for scope in search_scopes:
        for pattern, fixed in UNIT_PATTERNS:
            m = pattern.search(scope)
            if m:
                if fixed:
                    return fixed
                unit = m.group(1).replace("Ω", "Ω").replace("μ", "µ")
                return unit
    return None


def pretag_question(
    section: str,
    combined_text: str,
    valid_tags: set[str],
    legacy_oos: set[str],
) -> tuple[dict[str, Any], list[str]]:
    """Conservative regex keyword pre-tagger strictly constrained to taxonomy/gate2027-ec.json."""
    text = combined_text.lower()
    scores: list[tuple[int, int, str, list[str]]] = []  # (score, strong_hits, tag, matched_terms)

    for tag, strong_pats, weak_pats in TAG_RULES:
        if section == "GA" and not tag.startswith("GA."):
            continue
        if section == "EC" and tag.startswith("GA."):
            continue
        if tag not in valid_tags:
            continue

        matched: list[str] = []
        strong_hits = 0
        weak_hits = 0
        for pat in strong_pats:
            if re.search(pat, text, re.IGNORECASE):
                strong_hits += 1
                matched.append(pat)
        for pat in weak_pats:
            if re.search(pat, text, re.IGNORECASE):
                weak_hits += 1
                matched.append(pat)
        total = strong_hits * 3 + weak_hits
        if total > 0:
            scores.append((total, strong_hits, tag, matched))

    scores.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    notes: list[str] = []

    if not scores:
        fallback = "GA.quantitative.arithmetic" if section == "GA" else "NS.circuits.node-mesh"
        notes.append(f"TAG_FALLBACK | tag={fallback} score=0 reason=no keyword match")
        status = "out_of_syllabus" if fallback in legacy_oos else "in_syllabus"
        return {
            "subject_code": fallback.split(".")[0],
            "primary_tag": fallback,
            "secondary_tags": [],
            "gate_2027_status": status,
            "oos_reason": "Legacy syllabus topic (flagged for Milestone 3 review)" if status == "out_of_syllabus" else None,
        }, notes

    best_score, best_strong, best_tag, _ = scores[0]
    runner_score = scores[1][0] if len(scores) > 1 else 0
    subj_code = best_tag.split(".")[0]
    status = "out_of_syllabus" if best_tag in legacy_oos else "in_syllabus"

    # Secondary tag only if another distinct tag also hits a strong term with meaningful score
    secondary: list[str] = []
    for sc, st_hits, tg, _ in scores[1:]:
        if tg != best_tag and st_hits >= 1 and sc >= 3 and len(secondary) < 2:
            secondary.append(tg)

    if best_strong == 0 or best_score < 3:
        notes.append(
            f"TAG_LOW_CONFIDENCE | tag={best_tag} score={best_score} strong={best_strong} "
            f"runner_up={scores[1][2] if len(scores) > 1 else 'none'}({runner_score}) reason=weak keyword match only"
        )
    elif runner_score >= best_score - 1 and len(scores) > 1:
        notes.append(
            f"TAG_LOW_CONFIDENCE | tag={best_tag} score={best_score} strong={best_strong} "
            f"runner_up={scores[1][2]}({runner_score}) reason=close tie between candidate tags"
        )

    return {
        "subject_code": subj_code,
        "primary_tag": best_tag,
        "secondary_tags": secondary,
        "gate_2027_status": status,
        "oos_reason": "Legacy syllabus topic (flagged for Milestone 3 review)" if status == "out_of_syllabus" else None,
    }, notes


def lookup_manifest_meta(paper_id: str) -> tuple[str | None, str | None]:
    if not MANIFEST_PATH.is_file():
        return None, None
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    archives = manifest.get("archives", [])
    archive_id = archives[0]["id"] if archives else None
    for entry in manifest.get("papers", []):
        if entry.get("paper_id") == paper_id:
            return entry.get("organizing_institute"), archive_id
    return None, archive_id


def crop_diagram_region(
    page: pymupdf.Page,
    stem_and_diag_segs: list[QuestionSegment],
    vis_by_seg: list[dict[str, Any]],
) -> tuple[int, tuple[float, float, float, float]] | None:
    """Compute a clean diagram crop bbox on a single page when options are plain text."""
    # Prefer dedicated blank-col0 diagram row(s) so row labels stay intact
    diag_rows = [
        (seg, vis)
        for seg, vis in zip(stem_and_diag_segs, vis_by_seg)
        if seg.kind == "diagram" and (vis["has_images"] or vis["has_diagram_drawings"])
    ]
    if diag_rows:
        pidx = diag_rows[0][0].page_idx
        if all(s.page_idx == pidx for s, _ in diag_rows):
            return pidx, union_bbox([s.col1_bbox for s, _ in diag_rows])

    # Otherwise gather diagram image/drawing boxes inside stem segment(s) on one page
    boxes: list[tuple[float, float, float, float]] = []
    pages: set[int] = set()
    for seg, vis in zip(stem_and_diag_segs, vis_by_seg):
        seg_boxes = list(vis["img_bboxes"])
        if vis["has_diagram_drawings"]:
            seg_boxes.extend(vis["drawing_bboxes"])
        if seg_boxes:
            pages.add(seg.page_idx)
            boxes.extend(seg_boxes)
    if len(pages) == 1 and boxes:
        return next(iter(pages)), union_bbox(boxes)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Parse official GATE ECE PDFs into schema-valid JSON.")
    parser.add_argument("--year", type=int, required=True, help="Exam year (e.g., 2025)")
    parser.add_argument("--set", type=int, required=True, choices=[1, 2, 3], dest="set_num", help="Set number (1-3)")
    parser.add_argument("--q-pdf", type=Path, required=True, help="Path to official question paper PDF")
    parser.add_argument("--key-pdf", type=Path, default=None, help="Path to official answer key PDF")
    parser.add_argument("--out", type=Path, default=None, help="Output JSON path (default data/papers/<YEAR>/EC-<YEAR>-S<SET>.json)")
    parser.add_argument("--review-log", type=Path, default=DEFAULT_REVIEW_LOG, help="Audit log path (default review-needed.txt)")
    parser.add_argument("--dpi", type=int, default=200, help="Raster DPI for PNG crops (default 200)")
    args = parser.parse_args()

    paper_id = f"EC-{args.year}-S{args.set_num}"
    out_path = args.out or (DEFAULT_PAPERS_ROOT / str(args.year) / f"{paper_id}.json")
    figures_dir = DEFAULT_FIGURES_ROOT / str(args.year)

    if not args.q_pdf.is_file():
        print(f"ERROR: Question PDF not found: {args.q_pdf}", file=sys.stderr)
        return 1
    if args.key_pdf is not None and not args.key_pdf.is_file():
        print(f"ERROR: Key PDF not found: {args.key_pdf}", file=sys.stderr)
        return 1

    _, valid_tags, legacy_oos = load_taxonomy()

    review_entries: list[str] = []
    if args.key_pdf is not None:
        key_map, key_warnings = parse_answer_key_pdf(args.key_pdf)
        for w in key_warnings:
            review_entries.append(f"{paper_id} | KEY_PARSER_WARNING | {w}")
    else:
        key_map = {}
        review_entries.append(f"{paper_id} | KEY_MISSING | No --key-pdf supplied; all keys marked unverified.")

    parsed_questions = parse_question_pdf(args.q_pdf)
    if not parsed_questions:
        parsed_questions = parse_borderless_question_pdf(args.q_pdf)
        if parsed_questions:
            review_entries.append(
                f"{paper_id} | BORDERLESS_FALLBACK_USED | Bordered table extraction yielded 0 rows; used coordinate-based borderless segmenter."
            )
    q_by_num: dict[int, ParsedQuestion] = {}
    for pq in parsed_questions:
        if pq.q_num in q_by_num:
            review_entries.append(f"{paper_id}-Q{pq.q_num:02d} | DUPLICATE_QUESTION_TABLE | Duplicate table for Q.{pq.q_num}")
            continue
        q_by_num[pq.q_num] = pq

    # Clean stale figures for this paper only
    if figures_dir.is_dir():
        for stale in figures_dir.glob(f"{paper_id}-Q*-fig*.png"):
            stale.unlink()

    doc = pymupdf.open(str(args.q_pdf))
    rep_xrefs = find_repeating_image_xrefs(doc)
    first_page_text = doc[0].get_text("text") or "" if len(doc) else ""
    m_org = re.search(r"Organizing\s+Institute\s*:\s*([^\n]+)", first_page_text, re.IGNORECASE)
    pdf_org_inst = m_org.group(1).strip() if m_org else None

    # Determine ordered question list (union of key_map and extracted questions)
    all_q_nums = sorted(set(key_map.keys()) | set(q_by_num.keys()))
    if not all_q_nums:
        print(f"ERROR: No questions found in {args.q_pdf} or {args.key_pdf}", file=sys.stderr)
        doc.close()
        return 1

    questions_out: list[dict[str, Any]] = []
    stats = Counter()

    for q_num in all_q_nums:
        qid = f"{paper_id}-Q{q_num:02d}"
        krec = key_map.get(q_num)
        pq = q_by_num.get(q_num)

        section = krec.section if krec else ("GA" if q_num <= 10 else "EC")
        marks = krec.marks if krec else (1 if (q_num <= 5 or 11 <= q_num <= 35) else 2)

        # Inspect segments and visuals
        stem_segs: list[QuestionSegment] = []
        opt_segs: dict[str, QuestionSegment] = {}
        vis_stem: list[dict[str, Any]] = []
        vis_opts: dict[str, dict[str, Any]] = {}
        pdf_pages: list[int] = []

        if pq:
            seen_pages: set[int] = set()
            for seg in pq.segments:
                if seg.page_idx + 1 not in seen_pages:
                    pdf_pages.append(seg.page_idx + 1)
                    seen_pages.add(seg.page_idx + 1)
                vis = inspect_bbox_visuals(doc[seg.page_idx], seg.col1_bbox, rep_xrefs)
                if seg.kind == "option" and seg.option_key:
                    # Skip truly empty trailing rows miscoded as nothing; keep option even if blank/diagram-only
                    opt_segs[seg.option_key] = seg
                    vis_opts[seg.option_key] = vis
                else:
                    # Drop completely empty blank spacer rows (no text, no non-watermark image/drawing)
                    if seg.kind == "diagram" and not seg.text and not vis["has_images"] and not vis["has_diagram_drawings"]:
                        continue
                    stem_segs.append(seg)
                    vis_stem.append(vis)

        stem_text = "\n\n".join(s.text for s in stem_segs if s.text).strip()
        raw_options_present = sorted(opt_segs.keys())

        # Determine q_type (key PDF wins when available)
        if krec:
            q_type = krec.q_type
        elif len(raw_options_present) == 4:
            q_type = "MCQ"
        else:
            q_type = "NAT"

        neg_frac, neg_marks = negative_info(q_type, marks)

        # Decide extraction mode and figure cropping
        opt_has_visual = any(v["has_images"] or v["has_diagram_drawings"] for v in vis_opts.values())
        opt_has_heavy_math = any(v["heavy_math"] for v in vis_opts.values())
        stem_has_images = any(v["has_images"] for v in vis_stem)
        stem_has_diag_drawings = any(v["has_diagram_drawings"] for v in vis_stem)
        stem_has_text_beside_img = any(
            seg.kind == "stem" and vis["text_beside_image"]
            for seg, vis in zip(stem_segs, vis_stem)
        )
        stem_has_heavy_math = any(v["heavy_math"] for v in vis_stem)
        sparse_text = len(re.sub(r"[^A-Za-z0-9]", "", stem_text)) < 20
        raw_opt_text = "\n".join(s.text for s in opt_segs.values())
        has_cid_artifact = "(cid:" in stem_text or "(cid:" in raw_opt_text

        figures: list[dict[str, Any]] = []
        extraction_mode = "text"

        if pq and pq.segments:
            need_card = (
                sparse_text
                or opt_has_visual
                or opt_has_heavy_math
                or stem_has_heavy_math
                or stem_has_text_beside_img
                or has_cid_artifact
            )
            need_diagram = (not need_card) and (stem_has_images or stem_has_diag_drawings)

            # Restrict card bounding box to meaningful segments (skip trailing blank spacer rows)
            meaningful_segs = list(stem_segs) + list(opt_segs.values())
            if not meaningful_segs:
                meaningful_segs = pq.segments

            fig_rel = f"assets/figures/{args.year}/{qid}-fig1.png"
            fig_abs = ROOT / fig_rel

            if need_card:
                # Group row bboxes by page so multi-page questions stitch vertically
                by_page: dict[int, list[tuple[float, float, float, float]]] = {}
                for seg in meaningful_segs:
                    by_page.setdefault(seg.page_idx, []).append(seg.row_bbox)
                page_bboxes = [(pidx, union_bbox(bbs)) for pidx, bbs in sorted(by_page.items())]
                render_stitched_crop(doc, page_bboxes, fig_abs, dpi=args.dpi, pad=3.0)
                extraction_mode = "question_card_fallback"
                reasons = []
                if sparse_text:
                    reasons.append("sparse_text")
                if opt_has_visual:
                    reasons.append("option_diagrams")
                if stem_has_heavy_math or opt_has_heavy_math:
                    reasons.append("heavy_2d_math")
                if stem_has_text_beside_img:
                    reasons.append("labels_beside_image")
                if has_cid_artifact:
                    reasons.append("cid_artifact")
                reason_str = ",".join(reasons) or "visual_fidelity"
                figures.append(
                    {
                        "id": "fig1",
                        "path": fig_rel,
                        "kind": "card",
                        "alt": f"Question card for {qid} ({reason_str.replace(',', ', ')})",
                    }
                )
                stats["figures_saved"] += 1
                stats["card_crops"] += 1
                if sparse_text:
                    review_entries.append(f"{qid} | SPARSE_TEXT_CARD_FALLBACK | Saved full question-card crop ({fig_rel})")
            elif need_diagram:
                diag_clip = crop_diagram_region(doc[stem_segs[0].page_idx], stem_segs, vis_stem)
                if diag_clip is not None:
                    pidx, dbox = diag_clip
                    render_stitched_crop(doc, [(pidx, dbox)], fig_abs, dpi=args.dpi, pad=6.0)
                    extraction_mode = "text_with_diagram"
                    figures.append(
                        {
                            "id": "fig1",
                            "path": fig_rel,
                            "kind": "diagram",
                            "alt": f"Diagram for {qid}",
                        }
                    )
                    stats["figures_saved"] += 1
                    stats["diagram_crops"] += 1
                else:
                    # Fallback to card if diagram spans pages unexpectedly
                    by_page = {}
                    for seg in meaningful_segs:
                        by_page.setdefault(seg.page_idx, []).append(seg.row_bbox)
                    page_bboxes = [(pidx, union_bbox(bbs)) for pidx, bbs in sorted(by_page.items())]
                    render_stitched_crop(doc, page_bboxes, fig_abs, dpi=args.dpi, pad=3.0)
                    extraction_mode = "question_card_fallback"
                    figures.append(
                        {
                            "id": "fig1",
                            "path": fig_rel,
                            "kind": "card",
                            "alt": f"Question card for {qid} (multi-page diagram)",
                        }
                    )
                    stats["figures_saved"] += 1
                    stats["card_crops"] += 1

        # Build options
        options_out: list[dict[str, str]] | None
        if q_type in {"MCQ", "MSQ"}:
            options_out = []
            for key in ("A", "B", "C", "D"):
                seg = opt_segs.get(key)
                vis = vis_opts.get(key)
                if seg is not None:
                    txt = seg.text
                    if not txt and vis and (vis["has_images"] or vis["has_diagram_drawings"]):
                        txt = "[See figure fig1.png]"
                    elif not txt:
                        txt = "[See figure fig1.png]" if figures else ""
                else:
                    txt = ""
                options_out.append({"key": key, "text_md": txt})
        else:
            options_out = None

        # Ensure stem_md always satisfies minLength: 1
        stem_md = stem_text
        if not stem_md:
            if figures:
                stem_md = f"![Question {q_num}]({figures[0]['path']})"
            else:
                stem_md = f"[Extraction missing for {qid} — see source PDF]"

        # Verify key strictly against extracted structure
        verify_issues: list[str] = []
        if krec is None:
            verify_issues.append("missing in official answer key table")
        else:
            if not krec.key_valid:
                verify_issues.append(krec.key_note or f"invalid key '{krec.raw_key}'")
            if pq is None:
                verify_issues.append("missing in question PDF table extraction")
            else:
                if q_type in {"MCQ", "MSQ"} and raw_options_present != ["A", "B", "C", "D"]:
                    verify_issues.append(f"expected options A-D for {q_type}, got {raw_options_present}")
                if q_type == "NAT" and raw_options_present:
                    verify_issues.append(f"NAT question unexpectedly had option rows {raw_options_present}")
                if not stem_text and not figures:
                    verify_issues.append("empty extracted stem and no saved card crop")

        official_key_verified = len(verify_issues) == 0
        if official_key_verified:
            stats["verified"] += 1
        else:
            reason = "; ".join(verify_issues)
            review_entries.append(f"{qid} | KEY_UNVERIFIED | {reason}")

        if pq is not None and (stem_md and not stem_md.startswith("[Extraction missing")):
            stats["parsed_cleanly"] += 1

        # Pre-tag strictly within taxonomy
        opt_concat = " ".join(o["text_md"] for o in (options_out or []) if not o["text_md"].startswith("[See figure"))
        tax_obj, tag_notes = pretag_question(section, f"{stem_text}\n{opt_concat}", valid_tags, legacy_oos)
        for tn in tag_notes:
            review_entries.append(f"{qid} | {tn}")
            if "TAG_FALLBACK" in tn:
                stats["tag_fallback"] += 1
            elif "TAG_LOW_CONFIDENCE" in tn:
                stats["tag_low_conf"] += 1

        unit = extract_unit(stem_text) if q_type == "NAT" else None

        answer_key_obj: dict[str, Any] = {
            "marks_to_all": krec.marks_to_all if krec else False,
            "choices": krec.choices if krec else None,
            "nat_ranges": krec.nat_ranges if krec else None,
            "unit": unit,
            "official_key_verified": official_key_verified,
        }
        if krec and krec.alt_choices:
            answer_key_obj["alt_choices"] = krec.alt_choices

        q_obj: dict[str, Any] = {
            "id": qid,
            "q_num": q_num,
            "section": section,
            "type": q_type,
            "marks": marks,
            "negative_marks": neg_marks,
            "negative_fraction": neg_frac,
            "shared_context_id": None,
            "stem_md": stem_md,
            "figures": figures,
            "options": options_out,
            "answer_key": answer_key_obj,
            "taxonomy": tax_obj,
            "provenance": {
                "pdf_page": pdf_pages[0] if pdf_pages else None,
                "pdf_pages": pdf_pages,
                "key_revision": "official_final_key" if krec else "missing_key",
                "extraction_mode": extraction_mode,
            },
        }
        questions_out.append(q_obj)

    doc.close()

    org_inst, archive_id = lookup_manifest_meta(paper_id)
    paper_obj: dict[str, Any] = {
        "paper_id": paper_id,
        "exam": "GATE",
        "branch": "EC",
        "year": args.year,
        "set": args.set_num,
        "organizing_institute": org_inst or pdf_org_inst or "",
        "total_marks": sum(q["marks"] for q in questions_out),
        "source_manifest_id": archive_id or "iitm-2027-official-portal",
        "shared_contexts": [],
        "questions": questions_out,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(paper_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Write review-needed.txt
    header = [
        f"# review-needed.txt — generated by scripts/parse_gate_pdf.py for {paper_id}",
        f"# Total questions: {len(questions_out)} | Verified keys: {stats['verified']} | Figures saved: {stats['figures_saved']} "
        f"(card={stats['card_crops']}, diagram={stats['diagram_crops']})",
        f"# Flagged entries: {len(review_entries)}",
        "",
    ]
    args.review_log.write_text("\n".join(header + review_entries) + "\n", encoding="utf-8")

    flagged_qids = {
        line.split("|", 1)[0].strip()
        for line in review_entries
        if line.startswith(f"{paper_id}-Q")
    }
    print(f"Parsed {paper_id} -> {out_path.relative_to(ROOT)}")
    print(f"  Questions total       : {len(questions_out)} (total marks: {paper_obj['total_marks']})")
    print(f"  Parsed cleanly        : {stats['parsed_cleanly']}")
    print(f"  official_key_verified : {stats['verified']}")
    print(f"  Figures saved         : {stats['figures_saved']} (diagram={stats['diagram_crops']}, card={stats['card_crops']})")
    print(f"  Review entries        : {len(review_entries)} across {len(flagged_qids)} question(s)")
    print(f"  Tag flags             : low_conf={stats['tag_low_conf']}, fallback={stats['tag_fallback']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
