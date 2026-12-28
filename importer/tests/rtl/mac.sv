module mac (
    input  logic               clk,
    input  logic               rst_n,
    input  logic               en,
    input  logic signed [7:0]  a,
    input  logic signed [7:0]  b,
    output logic signed [19:0] acc
);
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n)
            acc <= '0;
        else if (en)
            acc <= acc + a * b;
endmodule
