// Hand-checked design 3: Moore FSM detecting the bit pattern 1-0-1 (overlapping); 4 states.
module fsm_seq (
  input  logic clk,
  input  logic rst_n,
  input  logic din,
  output logic hit
);
  localparam logic [1:0] S_IDLE = 2'd0, S_1 = 2'd1, S_10 = 2'd2, S_101 = 2'd3;
  logic [1:0] state, next;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) state <= S_IDLE;
    else        state <= next;
  end

  always_comb begin
    next = state;
    case (state)
      S_IDLE:  next = din ? S_1   : S_IDLE;
      S_1:     next = din ? S_1   : S_10;
      S_10:    next = din ? S_101 : S_IDLE;
      S_101:   next = din ? S_1   : S_10;
      default: next = S_IDLE;
    endcase
  end

  assign hit = (state == S_101);
endmodule
