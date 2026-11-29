// Hand-checked design 5: hierarchy tree_top -> sum4 -> 3 x add2 (depth 3, 4 instances).
module add2 #(parameter int W = 8) (
  input  logic [W-1:0] x,
  input  logic [W-1:0] y,
  output logic [W:0]   s
);
  assign s = x + y;
endmodule

module sum4 #(parameter int W = 8) (
  input  logic [W-1:0] a,
  input  logic [W-1:0] b,
  input  logic [W-1:0] c,
  input  logic [W-1:0] d,
  output logic [W+1:0] s
);
  logic [W:0] s0, s1;
  add2 #(.W(W))     u0 (.x(a),  .y(b),  .s(s0));
  add2 #(.W(W))     u1 (.x(c),  .y(d),  .s(s1));
  add2 #(.W(W + 1)) u2 (.x(s0), .y(s1), .s(s));
endmodule

module tree_top (
  input  logic       clk,
  input  logic [7:0] a,
  input  logic [7:0] b,
  input  logic [7:0] c,
  input  logic [7:0] d,
  output logic [9:0] s_q
);
  logic [9:0] s;
  sum4 #(.W(8)) u_sum (.a(a), .b(b), .c(c), .d(d), .s(s));
  always_ff @(posedge clk) s_q <= s;
endmodule
