// Arrays and loop variables that several processes write.
module shared_writes (
    input  logic       clk, we, we2,
    input  logic [1:0] a, b,
    input  logic [3:0] d, e,
    output logic [3:0] p, q, swapped, folded
);
    logic [3:0] m[4];
    integer i;

    always @(posedge clk) begin
        if (we) m[a] <= d;
        p <= m[a];
    end
    always @(posedge clk) if (we2 && a != b) m[b] <= e;
    assign q = m[b];

    always @(posedge clk) for (i = 0; i < 4; i = i + 1) swapped[i] <= d[3 - i];
    always @* begin
        folded = 0;
        for (i = 0; i < 4; i = i + 1) folded = folded ^ (d >> i);
    end
endmodule
