// A memory that's written on two clocks. It needs a macro, because no flop has two clocks.
module two_clocks (
    input  logic       clk, clk2, we, we2,
    input  logic [1:0] a, b,
    input  logic [3:0] d, e,
    output logic [3:0] p, q
);
    logic [3:0] m[4];
    always @(posedge clk) if (we) m[a] <= d;
    always @(posedge clk2) if (we2) m[b] <= e;
    assign p = m[a];
    assign q = m[b];
endmodule
