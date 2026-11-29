// Hand-checked design 2: two-stage signed multiply-accumulate (Verilog-2001).
module mac_pipe (
  input                    clk,
  input                    clr,
  input  signed [7:0]      a,
  input  signed [7:0]      b,
  output reg signed [19:0] acc
);
  reg signed [7:0]  ra, rb;
  reg signed [15:0] prod;
  always @(posedge clk) begin
    ra   <= a;
    rb   <= b;
    prod <= ra * rb;
    acc  <= clr ? 20'sd0 : acc + prod;
  end
endmodule
