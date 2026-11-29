// Hand-checked design 6: 4-function ALU with a registered result and two flags.
module alu_case (
  input  logic       clk,
  input  logic [1:0] op,
  input  logic [7:0] a,
  input  logic [7:0] b,
  output logic [7:0] y,
  output logic       zero,
  output logic       parity
);
  logic [7:0] r;
  always_comb begin
    case (op)
      2'b00:   r = a + b;
      2'b01:   r = a - b;
      2'b10:   r = a & b;
      default: r = a << b[2:0];
    endcase
  end
  always_ff @(posedge clk) y <= r;
  assign zero   = (y == 8'd0);
  assign parity = ^y;
endmodule
