// Hand-checked design 1: W-bit up counter with synchronous reset and enable.
module counter #(parameter int W = 8) (
  input  logic         clk,
  input  logic         rst,
  input  logic         en,
  output logic [W-1:0] q,
  output logic         wrap
);
  always_ff @(posedge clk) begin
    if (rst)     q <= '0;
    else if (en) q <= q + 1'b1;
  end
  assign wrap = en & (q == {W{1'b1}});
endmodule
