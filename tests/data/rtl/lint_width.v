// Lint-gate test: an 8-bit sum truncated into a 4-bit register (expect a WIDTH* warning).
module lint_width (
  input            clk,
  input      [7:0] a,
  output reg [3:0] q
);
  always @(posedge clk) q <= a + 8'd1;
endmodule
