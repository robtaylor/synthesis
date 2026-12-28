// Clocks and resets used in unusual ways, and names that only look like resets.
module controls (
    input  logic       clk, both, rst_n, first, d,
    input  logic [1:0] rst_vec,
    input  logic [7:0] a,
    output logic       by_reset, by_clock, inverted, start, vec, chained,
    output logic [7:0] split
);
    logic rst_q;
    logic [7:0] high = 8'h5a;
    always_ff @(posedge clk or posedge both) if (both) by_reset <= 0; else by_reset <= d;
    always_ff @(posedge both or negedge rst_n) if (!rst_n) by_clock <= 0; else by_clock <= ~by_clock;
    always_ff @(posedge clk or posedge rst_n) if (rst_n) inverted <= 1; else inverted <= d;
    always_ff @(posedge clk) if (first) start <= 0; else start <= d;
    always_ff @(posedge clk) if (rst_vec[1]) vec <= 1; else vec <= d;
    always_ff @(posedge clk) rst_q <= rst_vec[0];
    always_ff @(posedge clk) if (rst_q) chained <= 0; else chained <= d;
    always_ff @(posedge clk) high <= high ^ a;
    assign split = high;
endmodule
