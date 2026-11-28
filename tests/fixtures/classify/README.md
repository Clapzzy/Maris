Synthetic chips are 2x2 constant linear power: VH=-30 dB, VV=-20 dB.
Maris default stretches yield round(5/25*255)=51, round(2/27*255)=19,
round(10/30*255)=85. AIS broad codes 70–79 cargo, 80–89 tanker,
30 fishing; 52 tug is other. Unknown codes are excluded.
The confusion matrix is hand counted; 3 of 5 predictions are correct.
XML is minimal synthetic metadata in the structure observed in the official
OpenSARShip scene ZIP for the scene named in cases.json (2026-11-28 probe).
No public chip imagery or AIS personal data is included.

v2.json supplies support boundaries (29/30), hand-counted metric expectations
for cases.json, and an asymmetric 2x2 RGB chip with its hand-reversed pixels.
For the cargo-majority baseline: accuracy=2/5, balanced accuracy=1/4,
macro-F1=(4/7)/4=1/7. Model balanced accuracy=(1/2+1+0+1)/4=5/8;
macro-F1=(1/2+2/3+0+1)/4=13/24. All sources remain synthetic.
The archive-2 variant reproduces the exact terminal `<\ShipList>` typo
observed in its 840050-byte S1A ... 007535_00A699_2D00 scene ZIP. Only that
terminal tag is repaired in memory and recorded; interior XML damage fails direct
parsing and prepare records the whole scene exclusion.

encoding_mismatch.xml declares UTF-8 but encodes fullwidth hyphens (U+FF0D) as
GB18030 bytes A3 AD, reproducing archive-2 Callsign defects. Decoding is strict,
with no replacement or lost bytes. bare_ampersand.xml includes one stray & and
valid named/decimal/hex entities, whose expected literal text is hand written
in the test. unrepairable.xml reproduces a bare < in an AIS name plus the
terminal typo; repairing the terminal tag must still exclude the scene and
record the remaining parse position (line 1, column 61).
