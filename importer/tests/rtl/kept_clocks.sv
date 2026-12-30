// Clocks and resets that cross the boundaries of modules that are kept.

// Uses the falling edge.
module falling (input logic clk, input logic [3:0] d, output logic [3:0] q);
  always_ff @(negedge clk) q <= d + 4'd3;
endmodule

// Passes a clock on, through another module as well.
module inner (input logic clk, input logic [3:0] a, output logic out, output logic [3:0] y);
  assign out = clk;
  assign y = a * 4'd5 ^ (a >> 1);
endmodule

module outer (input logic clk, input logic [3:0] a, output logic out, output logic [3:0] y);
  logic [3:0] t;
  inner i (.clk, .a(a + 4'd3), .out, .y(t));
  assign y = t + a;
endmodule

// Makes a reset from a register.
module resetter (input logic clk, rst_n, output logic out_n);
  logic first;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) {out_n, first} <= 2'b00;
    else {out_n, first} <= {first, 1'b1};
endmodule

module kept_clocks (input logic clk, rst_n, input logic [3:0] d, output logic [3:0] p, q, r);
  logic out_n, through;
  logic [3:0] y, half;
  resetter s (.clk, .rst_n, .out_n);
  outer o (.clk, .a(d), .out(through), .y);
  falling f (.clk, .d, .q(half));
  always_ff @(posedge through or negedge out_n) if (!out_n) p <= '0; else p <= p ^ y;
  always_ff @(posedge clk) r <= half + p;
  assign q = r ^ y;
endmodule
