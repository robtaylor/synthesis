// Arrays that look like memories to a careless reader, and stay registers or constants.
module counter_with_power_up (input logic clk, output logic [1:0] q);
    initial q = 2;
    always_ff @(posedge clk) q <= q + 1;
endmodule

module arrays (
    input  logic       clk, clk2, rst_n,
    input  logic [3:0] d, e,
    input  logic [7:0] a,
    output logic [3:0] own_clock, other_clock, synchronized_reset,
    output logic [15:0] table_,
    output logic [1:0] first, second
);
    // Each element has a process and a clock of its own.
    logic [3:0] captured[2];
    always_ff @(posedge clk) captured[0] <= d;
    always_ff @(posedge clk2) captured[1] <= e;
    assign own_clock = captured[0];
    assign other_clock = captured[1];

    // An element is an asynchronous reset.
    logic released[2];
    always_ff @(posedge clk or negedge rst_n) if (!rst_n) released[0] <= 0; else released[0] <= 1;
    always_ff @(posedge clk or negedge rst_n) if (!rst_n) released[1] <= 0; else released[1] <= released[0];
    always_ff @(posedge clk or negedge released[1])
        if (!released[1]) synchronized_reset <= 0;
        else synchronized_reset <= d;

    // A table that's worked out from its own earlier entries.
    logic [15:0] powers[256];
    initial begin
        powers[0] = 1;
        for (int i = 1; i < 256; i++) powers[i] = powers[i - 1] * 3;
    end
    assign table_ = powers[a];

    counter_with_power_up u0 (.clk(clk), .q(first));
    counter_with_power_up u1 (.clk(clk2), .q(second));
endmodule
