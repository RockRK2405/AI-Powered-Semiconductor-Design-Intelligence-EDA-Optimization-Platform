// Hand-checked design 7: generate loop, N = 4 lanes, each a registered 4-bit XOR.
module gen_lanes #(parameter int N = 4) (
  input  logic           clk,
  input  logic [4*N-1:0] a,
  input  logic [4*N-1:0] b,
  output logic [4*N-1:0] y
);
  for (genvar i = 0; i < N; i = i + 1) begin : g_lane
    always_ff @(posedge clk) y[4*i +: 4] <= a[4*i +: 4] ^ b[4*i +: 4];
  end
endmodule
