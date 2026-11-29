// Lint-gate test: a missing semicolon (expect a syntax error).
module lint_syntax (
  input  clk,
  input  d,
  output reg q
);
  always @(posedge clk) q <= d
endmodule
